"""Frozen case sets, independent quality reviews, case-paired statistics and guarded decisions."""
import json
import math
import statistics
from collections import defaultdict,Counter
from knowledge_engine.automation.schemas import Case,QualityPolicy,Labor,Quantity
from knowledge_engine.automation.repository import signature
from .metrics import describe,wilson,paired_bootstrap,classification,labor_cost,saving

ARMS=('HUMAN_ONLY','AI_ONLY','HUMAN_AI_HYBRID','HUMAN_REDESIGNED')


def create_dataset(repo,snapshot_id,name,cases,policy,activity_ids=None,covers_full_task=False):
    snapshot=repo.require_current(snapshot_id);policy=QualityPolicy.model_validate(policy)
    activity_ids=activity_ids or []
    if not set(activity_ids)<=set(snapshot['payload']['activity_ids']):raise ValueError('Unknown benchmark activity scope')
    if covers_full_task and (not activity_ids or set(activity_ids)!=set(snapshot['payload']['activity_ids'])):
        raise ValueError('Full task benchmark must cover every current activity explicitly')
    cases=[Case.model_validate(c) for c in cases]
    if not cases or len(cases)>1000 or len({c.case_id for c in cases})!=len(cases):raise ValueError('Unique cases required, maximum 1000')
    hashes=[signature(c.inputs) for c in cases]
    if len(set(hashes))!=len(hashes):raise ValueError('Duplicate input hashes across cases/splits would leak final cases')
    for prior in repo.list(snapshot['workspace'],'benchmark_cases',10000,snapshot_id):
        for case,h in zip(cases,hashes):
            if h==prior['payload']['input_hash'] and case.split!=prior['payload']['split'] and 'FINAL' in (case.split,prior['payload']['split']):
                raise ValueError('Final case already appears in another dataset split; data leakage blocked')
    for case in cases:
        if case.evidence_type=='RECORDED' and not case.source_ids:raise ValueError('Recorded case requires source evidence')
        for sid in case.source_ids:
            if not repo.db.execute('SELECT 1 FROM sources WHERE run=? AND id=?',(snapshot['workspace'],sid)).fetchone():raise ValueError('Case source missing')
    source_versions={}
    for case in cases:
        for sid in set(case.source_ids)|set(case.inputs.get('source_ids',[])):
            row=repo.db.execute("SELECT json_extract(value,'$.content_hash') FROM sources WHERE run=? AND id=?",(snapshot['workspace'],sid)).fetchone()
            if not row:raise ValueError('Case input source missing')
            source_versions[sid]=row[0]
    manifest=[{'case_id':c.case_id,'input_hash':signature(c.inputs),'case_hash':signature(c.model_dump()),'split':c.split} for c in cases]
    scope={'activity_ids':sorted(activity_ids),'covers_full_task':covers_full_task}
    dataset=repo.put('benchmark_datasets',snapshot['workspace'],{'name':name,'policy':policy.model_dump(),'scope':scope,
        'manifest':manifest,'source_versions':source_versions,'dataset_hash':signature([manifest,policy.model_dump(),source_versions,scope]),'task_version':snapshot['payload']['task_version']},
        snapshot_id=snapshot_id,status='FROZEN')
    for case in cases:
        repo.put('benchmark_cases',snapshot['workspace'],{**case.model_dump(),'input_hash':signature(case.inputs)},snapshot_id=snapshot_id,parent_id=dataset['id'])
    return dataset


def cases_for(repo,dataset_id,split,include_answers=False):
    dataset=repo.require_current(dataset_id)
    check_source_versions(repo,dataset)
    cases=[c for c in repo.list(dataset['workspace'],'benchmark_cases',10000) if c['parent_id']==dataset_id and c['payload']['split']==split]
    if include_answers:return cases
    return [{**c,'payload':{k:v for k,v in c['payload'].items() if k not in ('expected','requirements')}} for c in cases]


def check_source_versions(repo,dataset):
    for sid,version in dataset['payload'].get('source_versions',{}).items():
        row=repo.db.execute("SELECT json_extract(value,'$.content_hash') FROM sources WHERE run=? AND id=?",(dataset['workspace'],sid)).fetchone()
        if not row or row[0]!=version:raise ValueError('STALE benchmark source version; freeze a new dataset')


def evaluate(output,expected,policy,review=None):
    policy=QualityPolicy.model_validate(policy);review=review or {};metrics={};quality=None
    if policy.quality_method=='exact' and expected is not None:quality=float(output==expected)
    elif policy.quality_method=='numeric' and expected is not None:
        a=float(output);b=float(expected)
        if not math.isfinite(a) or not math.isfinite(b):raise ValueError('Nonfinite quality input')
        error=abs(a-b);metrics={'absolute_error':error,'relative_error':error/abs(b) if b else None}
        quality=float(error<=policy.absolute_tolerance+policy.relative_tolerance*abs(b))
    elif policy.quality_method=='classification' and expected is not None:
        metrics=classification(expected,output);quality=metrics['f1_micro']
    elif policy.quality_method in ('human_rubric','llm_rubric'):
        if review.get('method')==policy.quality_method and review.get('reviewer') and review.get('evidence'):
            quality=review.get('quality')
            if quality is not None and (not math.isfinite(quality) or not 0<=quality<=1):raise ValueError('Quality outside 0..1')
    gates=review.get('gates',{})
    if any(type(v) is not bool for v in gates.values()):raise ValueError('Quality gates must be booleans')
    if gates and (not review.get('reviewer') or not review.get('evidence')):raise ValueError('Gate findings require independent reviewer and evidence')
    missing=[g for g in policy.required_gates if g not in gates];failed=[g for g in policy.required_gates if gates.get(g) is False]
    accepted=False if failed else None if quality is None or missing else quality>=policy.min_quality
    return {'quality':quality,'metrics':metrics,'accepted':accepted,'missing_gates':missing,'failed_gates':failed,
        'review':review,'quality_policy':policy.model_dump()}


def blind_review_packet(repo,benchmark_id):
    record=repo.require_current(benchmark_id);case=repo.get(record['payload']['case_record'])
    dataset=repo.get(record['parent_id'])
    return {'review_token':signature([benchmark_id,'blind-review-v1']),
        'output':record['payload']['output'],'requirements':case['payload']['requirements'],
        'reference_output':case['payload']['expected'],'quality_policy':dataset['payload']['policy'],
        'note':'Arm, elapsed time, costs and model identity intentionally omitted for independent review'}


def record_result(repo,dataset_id,case_id,arm,measurement,output,review=None,execution_id=None,repeat=0):
    if arm not in ARMS:raise ValueError('Unknown experiment arm')
    dataset=repo.require_current(dataset_id);case=next((c for c in repo.list(dataset['workspace'],'benchmark_cases',10000)
        if c['parent_id']==dataset_id and c['payload']['case_id']==case_id),None)
    if not case:raise ValueError('Case not in frozen dataset')
    check_source_versions(repo,dataset)
    if measurement.get('input_hash')!=case['payload']['input_hash']:raise ValueError('Experiment input version mismatch')
    if repeat<0 or not isinstance(repeat,int):raise ValueError('Invalid repeat index')
    allowed={'input_hash','elapsed_seconds','labor','rates','currency','direct_cost','evidence_type','status','human_intervention',
        'exception_handled','method','baseline_id','model','prompt_version','price_version','tokens','api_cost','compute_cost','external_cost','storage_cost','operating_conditions'}
    if set(measurement)-allowed:raise ValueError('Unknown measurement fields')
    if measurement.get('evidence_type') not in ('MEASURED','RECORDED','USER_PROVIDED','ESTIMATED','SIMULATED'):raise ValueError('Execution evidence required')
    if case['payload']['evidence_type']=='SIMULATED' and measurement['evidence_type']!='SIMULATED':raise ValueError('Synthetic cases must remain SIMULATED')
    if not measurement.get('method') or not measurement.get('currency'):raise ValueError('Method and currency required')
    for key in ('elapsed_seconds','direct_cost','api_cost','compute_cost','external_cost','storage_cost'):
        value=measurement.get(key)
        if value is not None and (isinstance(value,bool) or not math.isfinite(value) or value<0):raise ValueError('Invalid nonnegative measurement')
    labor=[Labor.model_validate(v).model_dump() for v in measurement.get('labor',[])]
    if 'labor' not in measurement:raise ValueError('Explicit labor list required; zero labor must be observed, not assumed')
    if measurement.get('status') not in ('SUCCEEDED','FAILED','TIMEOUT','TOOL_FAILURE','ESCALATED','POLICY_VIOLATION','QUALITY_FAILED'):raise ValueError('Explicit execution outcome required')
    rates=measurement.get('rates',{})
    if any(v is not None and (not math.isfinite(v) or v<0) for v in rates.values()):raise ValueError('Invalid role rate')
    labor_value=labor_cost(labor,rates);direct=measurement.get('direct_cost')
    components=[measurement.get(k) for k in ('api_cost','compute_cost','external_cost','storage_cost')]
    cost=None if labor_value is None or direct is None or any(v is None for v in components) else labor_value+direct+sum(components)
    assessed=evaluate(output,case['payload']['expected'],dataset['payload']['policy'],review)
    intervention=measurement.get('human_intervention',False) or bool(labor)
    if measurement['status']!='SUCCEEDED':assessed['accepted']=False
    if arm=='AI_ONLY' and intervention:assessed['accepted']=False
    if arm.startswith('HUMAN') and arm!='HUMAN_AI_HYBRID' and execution_id:raise ValueError('Human baseline cannot be an AI execution')
    if execution_id:
        execution=repo.require_current(execution_id)
        if execution['snapshot_id']!=dataset['snapshot_id']:raise ValueError('Execution task version mismatch')
        if execution['payload']['input_hash']!=case['payload']['input_hash']:raise ValueError('Execution input mismatch')
    payload={'dataset_id':dataset_id,'case_record':case['id'],'case_id':case_id,'split':case['payload']['split'],
        'input_hash':case['payload']['input_hash'],'arm':arm,'repeat':repeat,'measurement':{**measurement,'labor':labor},
        'output':output,'assessment':assessed,'labor_seconds':sum(p['seconds'] for p in labor),'cost':cost,
        'human_intervention':intervention,'execution_id':execution_id,'frequency_weight':case['payload']['frequency_weight'],
        'exception_case':case['payload']['case_type']!='NORMAL_CASE'}
    # Explicit repeat number makes duplicate button submission idempotent.
    key=[dataset_id,case_id,arm,repeat,repo.get(execution_id)['parent_id'] if execution_id else None]
    existing=repo.db.execute("SELECT id FROM extension_records WHERE workspace=? AND kind='benchmark_runs' AND fingerprint=?",(dataset['workspace'],signature(key))).fetchone()
    if existing:
        old=repo.get(existing[0])
        if signature(old['payload'])!=signature(payload):raise ValueError('Existing experiment repetition is immutable; use a new repeat number')
        return old
    result=repo.put('benchmark_runs',dataset['workspace'],payload,snapshot_id=dataset['snapshot_id'],parent_id=dataset_id,key=key,
        links=[(execution_id,'execution')] if execution_id else ())
    repo.put('quality_reviews',dataset['workspace'],assessed,snapshot_id=dataset['snapshot_id'],parent_id=result['id'])
    return result


def run_case(repo,dataset_id,case_id,prototype_id,repeat=0,split='VALIDATION',allow_paid=False):
    from knowledge_engine.automation.workflow import execute
    dataset=repo.require_current(dataset_id);prototype=repo.require_current(prototype_id)
    if dataset['snapshot_id']!=prototype['snapshot_id']:raise ValueError('Task version mismatch')
    case=next((c for c in cases_for(repo,dataset_id,split) if c['payload']['case_id']==case_id),None)
    if not case:raise ValueError('Case not in requested split')
    # Only inputs enter executor. Expected outputs/rubrics never enter the prototype.
    execution=execute(repo,prototype_id,case['payload']['inputs'],signature([dataset_id,case_id,prototype_id,repeat]),allow_paid=allow_paid)
    return execution


def compare(repo,dataset_id,split='FINAL',prototype_id=None):
    dataset=repo.require_current(dataset_id);policy=QualityPolicy.model_validate(dataset['payload']['policy'])
    check_source_versions(repo,dataset)
    runs=[r for r in repo.list(dataset['workspace'],'benchmark_runs',10000) if r['parent_id']==dataset_id and r['payload']['split']==split and r['status']!='STALE']
    if prototype_id:
        repo.require_current(prototype_id)
        runs=[r for r in runs if r['payload']['arm'] in ('HUMAN_ONLY','HUMAN_REDESIGNED') or
            r['payload']['execution_id'] and repo.get(r['payload']['execution_id'])['parent_id']==prototype_id]
    arms={};by_arm={};warnings=[]
    for arm in ARMS:
        group=[r['payload'] for r in runs if r['payload']['arm']==arm];by_case=defaultdict(list)
        for r in group:by_case[r['case_id']].append(r)
        by_arm[arm]=by_case;accepted=sum(r['assessment']['accepted'] is True for r in group)
        case_accepted=sum(all(r['assessment']['accepted'] is True for r in records) for records in by_case.values())
        known_cost=all(r['cost'] is not None for r in group);total=sum(r['cost'] for r in group) if group and known_cost else None
        weights=sum(r['frequency_weight'] for r in group)
        exceptions=[r for r in group if r['exception_case']]
        arms[arm]={'executions':len(group),'independent_cases':len(by_case),'repeat_counts':{k:len(v) for k,v in by_case.items()},
            'elapsed_seconds':describe([r['measurement'].get('elapsed_seconds') for r in group]),
            'labor_seconds':describe([r['labor_seconds'] for r in group]),'cost':describe([r['cost'] for r in group]),
            'quality':describe([r['assessment']['quality'] for r in group]),'accepted':accepted,
            'acceptance_rate':accepted/len(group) if group else None,'case_acceptance_ci':wilson(case_accepted,len(by_case)),
            'autonomous_acceptance_rate':sum(r['assessment']['accepted'] is True and not r['human_intervention'] for r in group)/len(group) if group else None,
            'human_intervention_rate':sum(r['human_intervention'] for r in group)/len(group) if group else None,
            'exception_handling_rate':sum(r['measurement'].get('exception_handled') is True for r in exceptions)/len(exceptions) if exceptions else None,
            'effective_cost_per_accepted_output':total/accepted if total is not None and accepted else None,
            'critical_failures':sum(bool(r['assessment']['failed_gates']) for r in group),
            'unknown_quality':sum(r['assessment']['accepted'] is None for r in group),
            'weighted_acceptance_rate':sum(r['frequency_weight']*(r['assessment']['accepted'] is True) for r in group)/weights if weights else None,
            'failures':dict(Counter(r['measurement']['status'] for r in group)),
            'currencies':sorted({r['measurement']['currency'] for r in group})}
    pairs={};decisions={}
    for target in ARMS[1:]:
        base=by_arm['HUMAN_ONLY'];other=by_arm[target];shared=sorted(set(base)&set(other));detail={}
        for metric in ('elapsed_seconds','labor_seconds','cost','quality'):
            def value(r):return r['measurement'].get(metric) if metric=='elapsed_seconds' else r['assessment'].get(metric) if metric=='quality' else r.get(metric)
            aligned=[]
            for cid in shared:
                a=[value(r) for r in base[cid]];b=[value(r) for r in other[cid]]
                if all(v is not None for v in a+b):aligned.append((statistics.mean(a),statistics.mean(b)))
            detail[metric]=paired_bootstrap(aligned)
            detail[metric]['saving_percent']=saving(statistics.mean(p[0] for p in aligned),statistics.mean(p[1] for p in aligned)) if aligned else None
        pairs[target]=detail
        real=all(r['measurement']['evidence_type'] in ('MEASURED','RECORDED') and r['measurement'].get('operating_conditions') for cid in shared for r in base[cid]+other[cid])
        if policy.quality_method=='llm_rubric':
            real=real and all(r['assessment']['review'].get('human_confirmed_by') and r['assessment']['review'].get('human_confirmation_evidence')
                for cid in shared for r in base[cid]+other[cid])
        ci=arms[target]['case_acceptance_ci'];quality_ci=detail['quality']['difference_ci']
        metrics_complete=all(detail[k]['n']==len(shared) for k in ('elapsed_seconds','labor_seconds','cost','quality'))
        labor_ci=detail['labor_seconds']['saving_percent_ci'];cost_ci=detail['cost']['saving_percent_ci']
        mixed_currency=len(set(arms[target]['currencies']+arms['HUMAN_ONLY']['currencies']))!=1
        versions={repo.get(r['execution_id'])['parent_id'] if r.get('execution_id') else
            (r['measurement'].get('model'),r['measurement'].get('prompt_version')) for records in other.values() for r in records}
        mixed_versions=len(versions)!=1
        failure=arms[target]['critical_failures']>0
        valid=(split=='FINAL' and len(shared)>=policy.min_cases and real and metrics_complete and not mixed_currency and not mixed_versions
            and ci is not None and ci[0]>=policy.min_acceptance and quality_ci is not None
            and quality_ci[0]>=-policy.noninferiority_margin and arms[target]['unknown_quality']==0
            and labor_ci is not None and labor_ci[0]>0 and cost_ci is not None and cost_ci[0]>0 and not failure)
        decisions[target]='VALIDATION_FAILED' if failure else ('VERIFIED_FULL_AUTOMATION' if target=='AI_ONLY' and arms[target]['human_intervention_rate']==0 else
            'VERIFIED_HYBRID_AUTOMATION' if target=='HUMAN_AI_HYBRID' else 'VERIFIED_PARTIAL_AUTOMATION') if valid else 'INSUFFICIENT_VALIDATION'
    payload={'dataset_id':dataset_id,'split':split,'prototype_id':prototype_id,'activity_scope':dataset['payload'].get('scope',{'covers_full_task':False,'activity_ids':[]}),
        'arms':arms,'paired':pairs,'decisions':decisions,
        'policy':policy.model_dump(),'warnings':['Repeated executions are clustered by case; confidence is not based on retry count',
            'USER_PROVIDED/SIMULATED/ESTIMATED runs cannot verify company automation',
            'Missing human measurements, costs or hard-gate findings remain unknown'],
        'run_ids':[r['id'] for r in runs],'scope':'comparison under frozen requirements; not personnel decisions'}
    return repo.put('metric_results',dataset['workspace'],payload,snapshot_id=dataset['snapshot_id'],parent_id=dataset_id,
        links=[(r['id'],'experiment') for r in runs])
