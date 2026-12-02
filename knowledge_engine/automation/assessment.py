"""Evidence-backed pre-assessment; unknown scores remain intervals, never midpoint guesses."""
import json
import math
from pathlib import Path
from .schemas import Criterion,Risk
from .repository import signature


def configuration(path=None):
    p=Path(path) if path else Path(__file__).resolve().parents[2]/'config/automation.json'
    config=json.loads(p.read_text(encoding='utf-8'));weights=config['weights']
    if set(weights)!=set(config['rubric']) or any(not math.isfinite(v) or v<=0 for v in weights.values()) or abs(sum(weights.values())-1)>1e-9:
        raise ValueError('Five positive weights must sum to one')
    thresholds=config['thresholds']
    if not 0<=thresholds['partial']<=thresholds['hybrid']<=thresholds['full']<=100:raise ValueError('Invalid thresholds')
    return config


def score(criteria,config):
    allowed={f'{dim}.{name}' for dim,names in config['rubric'].items() for name in names}
    if not set(criteria)<=allowed:raise ValueError('Unknown scoring criterion')
    dimensions={};coverage=0;low=high=0
    for dim,names in config['rubric'].items():
        values=[Criterion.model_validate(criteria.get(dim+'.'+name,{})) for name in names]
        known=[v.score for v in values if v.score is not None];fraction=len(known)/len(names)
        lower=sum(known)/len(names);upper=lower+100*(1-fraction)
        dimensions[dim]={'score':sum(known)/len(known) if fraction==1 else None,'known_mean':sum(known)/len(known) if known else None,
            'lower':lower,'upper':upper,'coverage':fraction,'missing':[n for n,v in zip(names,values) if v.score is None]}
        weight=config['weights'][dim];coverage+=weight*fraction;low+=weight*lower;high+=weight*upper
    total=low if all(d['coverage']==1 for d in dimensions.values()) else None
    return {'dimensions':dimensions,'score':total,'range':[low,high],'coverage':coverage,
        'risk_direction':config['risk_direction'],'criteria':{k:Criterion.model_validate(v).model_dump() for k,v in criteria.items()}}


def assess(repo,snapshot_id,criteria=None,activity_criteria=None,risks=None,config=None):
    snapshot=repo.require_current(snapshot_id);data=snapshot['payload'];config=config or configuration()
    # Validate supplied configuration with the same strict semantics as file settings.
    if set(config['weights'])!=set(config['rubric']) or any(not math.isfinite(w) or w<=0 for w in config['weights'].values()) or abs(sum(config['weights'].values())-1)>1e-9:
        raise ValueError('Invalid assessment weights')
    criteria={**observed_criteria(repo,snapshot),**(criteria or {})};activity_criteria=activity_criteria or {};risks=[Risk.model_validate(v) for v in (risks or [])]
    if not set(activity_criteria)<=set(data['activity_ids']):raise ValueError('Unknown activity')
    workspace=snapshot['workspace'];scored=score(criteria,config)
    blocking=any(r.unresolved and (r.impact>=4 or r.human_approval_required) for r in risks)
    supported=data['review'].get('verdict')=='SUPPORTED' and not data['task'].get('unresolved_conflicts')
    value=scored['score'];candidate='INSUFFICIENT_EVIDENCE'
    if blocking:status='BLOCKED_BY_RISK';candidate='HUMAN_REQUIRED'
    elif value is None:status='INSUFFICIENT_DATA'
    else:
        status='ASSESSMENT_COMPLETE';threshold=config['thresholds']
        candidate=('FULL_AUTOMATION_CANDIDATE' if value>=threshold['full'] and supported and not data['task'].get('approval_roles') else
            'HYBRID_AUTOMATION_CANDIDATE' if value>=threshold['hybrid'] else
            'PARTIAL_AUTOMATION_CANDIDATE' if value>=threshold['partial'] else 'HUMAN_REQUIRED')
    payload={**scored,'candidate':candidate,'task_id':data['task']['task_id'],'task_version':data['task_version'],
        'task_review':data['review'].get('verdict','UNKNOWN'),'uncertainties':data['task'].get('missing_information',[]),
        'conflicts':data['task'].get('unresolved_conflicts',[]),'risks':[r.model_dump() for r in risks],
        'expected_quality':scored['dimensions']['quality'],'observed_quality':None,
        'config':config,'config_hash':signature(config),'sensitivity':sensitivity(criteria,config),
        'scope':'pre-assessment only; not verified replacement','activity_results':[]}
    for aid in data['activity_ids']:
        activity=next((repo.get(r)['payload'] for r in data['activity_records'] if repo.get(r)['payload']['activity_id']==aid),{})
        from .snapshots import citations
        sources={c['source_id'] for c in citations(activity.get('signal'))}
        result=score({**observed_criteria(repo,snapshot,sources),**activity_criteria.get(aid,{})},config)
        result.update(activity_id=aid,candidate='INSUFFICIENT_EVIDENCE' if result['score'] is None else
            'PARTIAL_AUTOMATION_CANDIDATE' if result['score']>=config['thresholds']['partial'] and not blocking else 'HUMAN_REQUIRED')
        record=repo.put('activity_assessments',workspace,result,status='BLOCKED_BY_RISK' if blocking else
            'INSUFFICIENT_DATA' if result['score'] is None else 'ASSESSMENT_COMPLETE',snapshot_id=snapshot_id)
        payload['activity_results'].append(record['id'])
    run=repo.put('assessment_runs',workspace,{'config_hash':signature(config),'criteria_hash':signature([criteria,activity_criteria,risks and [r.model_dump() for r in risks]])},snapshot_id=snapshot_id)
    result=repo.put('task_assessments',workspace,payload,status=status,snapshot_id=snapshot_id,parent_id=run['id'])
    for risk in risks:repo.put('risk_events',workspace,risk.model_dump(),snapshot_id=snapshot_id,parent_id=result['id'])
    return result


def observed_criteria(repo,snapshot,sources=None):
    """Only inspect directly testable input properties, never infer quality/economics."""
    sources=set(snapshot['payload']['source_versions']) if sources is None else sources
    if not sources:return {}
    docs=[]
    for sid in sources:
        row=repo.db.execute('SELECT value FROM sources WHERE run=? AND id=?',(snapshot['workspace'],sid)).fetchone()
        if row:docs.append(json.loads(row[0]))
    result={}
    if len(docs)==len(sources) and all(d.get('segments') for d in docs):
        result['technical.digital_input']={'score':100,'evidence_type':'RECORDED','rationale':'All cited inputs have saved digital text segments; this does not establish complete task input coverage','source_ids':sorted(sources)}
    if len(docs)==len(sources) and all(d.get('access_status')=='FETCHED' for d in docs):
        result['technical.accessible_input']={'score':100,'evidence_type':'RECORDED','rationale':'Cited source bodies are locally available; hidden/uncollected inputs remain unknown','source_ids':sorted(sources)}
    if docs and len(docs)==len(sources) and all(d.get('platform')=='google_sheets' for d in docs):
        result['technical.structured_input']={'score':100,'evidence_type':'RECORDED','rationale':'Cited inputs use stored workbook table structures','source_ids':sorted(sources)}
    return result


def sensitivity(criteria,config):
    original=score(criteria,config)
    if original['score'] is None:return {'status':'UNKNOWN','reason':'Incomplete dimensions'}
    values=[]
    for dim in config['weights']:
        for factor in (.8,1.2):
            weights={k:v*(factor if k==dim else 1) for k,v in config['weights'].items()};total=sum(weights.values())
            values.append(sum(original['dimensions'][k]['score']*w/total for k,w in weights.items()))
    t=config['thresholds'];bands=lambda x:sum(x>=v for v in t.values())
    return {'status':'ESTIMATED','range':[min(values),max(values)],'classification_sensitive':len({bands(v) for v in values})>1,
        'assumption':'Each dimension weight varied +/-20%, then renormalized'}
