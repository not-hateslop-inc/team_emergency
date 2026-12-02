"""Synthetic fixtures only. These tests never become actual company benchmark evidence."""
import json
import math
from copy import deepcopy
from pathlib import Path
import pytest
from config import Settings
from knowledge_engine.storage import Store,digest
from knowledge_engine.schemas import SourceDocument,Segment,TASK_FIELDS
from knowledge_engine.automation.repository import Repository,signature
from knowledge_engine.automation.snapshots import sync
from knowledge_engine.automation.assessment import configuration,score,assess
from knowledge_engine.automation.schemas import Quantity,Prototype,QualityPolicy,Baseline
from knowledge_engine.automation.workflow import create_prototype,execute,dry_run
from knowledge_engine.benchmarking.metrics import unit_economics,wilson,paired_bootstrap,classification,saving
from knowledge_engine.benchmarking.baseline import register,start_timer,stop_timer,timer_summary,import_records
from knowledge_engine.benchmarking.experiment import create_dataset,record_result,compare,evaluate,cases_for
from knowledge_engine.organization.scenario import create_scenario,economic_summary,dependency_report


def q(value,unit,evidence='SIMULATED'):
    return {'value':value,'unit':unit,'evidence_type':evidence if value is not None else 'UNKNOWN',
        'method':'unit fixture' if value is not None else '',
        'assumptions':['Synthetic unit calculation'] if value is not None and evidence in ('SIMULATED','ESTIMATED') else []}


@pytest.fixture
def system(tmp_path):
    settings=Settings(overrides={'DATA_DIR':str(tmp_path/'data'),'OUTPUT_DIR':str(tmp_path/'out'),'SQLITE_PATH':str(tmp_path/'knowledge.db')})
    store=Store(settings,'fixture')
    fact={'value':'Recorded work','status':'FACT','evidence':[{'source_id':'source','location':'one','quote':'Recorded work'}]}
    task={field:([deepcopy(fact)] if field in ('related_internal_data_and_policies','main_activities','procedure','deliverables_and_results') else deepcopy(fact)) for field in TASK_FIELDS}
    aid='chunk:0';tid='task_'+digest(aid)[:16]
    task.update(task_id=tid,department_name='Fixture Department',owner_roles=['Operator'],collaborating_departments=[],
        task_category=None,operational_status='OBSERVED',missing_information=['Duration unknown'],unresolved_conflicts=[],
        approval_roles=[],review_roles=[],parent_task_id=None,related_task_ids=[],classification_evidence=[])
    task['task_name']['value']='교육 자료실 점검 및 관리'
    signal={'activity':fact,'trigger':fact,'department':'Fixture Department','roles':['Operator'],'outputs':[fact]}
    state={'run_id':'fixture','root_url':'https://fixture.notion.site/'+'a'*32,'tasks':[task],
        'task_groups':[{'name':task['task_name']['value'],'signal_ids':[aid],'merge_reason':'fixture'}],
        'analyses':{'chunk':{'chunk':'chunk','source_id':'source','result':{'task_signals':[signal],'document_category':'fixture'}}},
        'reviews':{tid:{'verdict':'PARTIAL'}},'usage':{'calls':0},'analysis_allowed_source_ids':['source'],
        'budget_block':{'reason':'Token limit reached'},'phase':'WAITING_FOR_BUDGET'}
    store.put(SourceDocument(source_id='source',url=state['root_url'],platform='notion',title='Fixture source',
        normalized_content='Recorded work',raw_content='Recorded work',segments=[Segment(location='one',text='Recorded work')],
        metadata={'public':True},content_hash=digest('Recorded work'),access_status='FETCHED'))
    store.save_run(state);store.db.close();repo=Repository(settings);snap=sync(repo,'fixture')[0]
    yield repo,snap,state
    repo.close()


def baseline(evidence='SIMULATED'):
    return {'elapsed_seconds':q(3600,'seconds',evidence),'annual_volume':q(1000,'cases/year',evidence),
        'labor':[{'role':'Operator','worker_alias':'fixture-worker','phase':'processing','seconds':3600}],
        'hourly_rates':{'Operator':q(30000,'KRW/hour',evidence)},'direct_cost':q(0,'KRW',evidence),
        'currency':'KRW','evidence_type':evidence,'method':'Synthetic timing fixture' if evidence=='SIMULATED' else 'Recorded source time log'}


def dataset(repo,snap,count=2,split='FINAL',evidence='SIMULATED',full_task=False):
    cases=[{'case_id':f'case{i}','split':split,'inputs':{'index':i},'expected':{'ok':i},'evidence_type':evidence,
        'source_ids':['source'] if evidence=='RECORDED' else []} for i in range(count)]
    return create_dataset(repo,snap['id'],'Synthetic fixture',cases,QualityPolicy(min_cases=2,min_acceptance=.1).model_dump(),
        snap['payload']['activity_ids'] if full_task else [],full_task)


def measurement(case,arm,evidence='SIMULATED'):
    return {'input_hash':case['payload']['input_hash'],'elapsed_seconds':3600 if arm=='HUMAN_ONLY' else 1200,
        'labor':[{'role':'Operator','worker_alias':'fixture-worker','phase':'processing' if arm=='HUMAN_ONLY' else 'review','seconds':3600 if arm=='HUMAN_ONLY' else 900}]
            if arm!='AI_ONLY' else [],'rates':{'Operator':30000},'currency':'KRW','direct_cost':0,
        'api_cost':0 if arm=='HUMAN_ONLY' else 500,'compute_cost':0,'external_cost':0,'storage_cost':0,
        'evidence_type':evidence,'status':'SUCCEEDED','method':'Synthetic fixture execution','operating_conditions':'same frozen inputs and requirements',
        'model':'fixture-model','prompt_version':'1'}


def review():
    return {'reviewer':'independent-fixture-reviewer','evidence':['fixed answer and safety checklist'],
        'gates':{g:True for g in QualityPolicy().required_gates}}


def test_migration_is_idempotent_foreign_keys_and_preserves_legacy(system):
    repo,snap,state=system;repo.migrate();repo.migrate()
    assert repo.legacy('fixture')==state
    assert repo.db.execute('PRAGMA foreign_key_check').fetchall()==[]
    assert len(repo.current('fixture'))==1
    assert sync(repo,'fixture')[0]['id']==snap['id']


def test_changed_task_stales_only_descendants_and_retains_history(system):
    repo,snap,state=system;a=assess(repo,snap['id']);p=create_prototype(repo,snap['id'],'library_audit',a['id'])
    state['tasks'][0]['task_name']['value']='Changed library work'
    with repo.db:repo.db.execute('UPDATE runs SET value=? WHERE id=?',(json.dumps(state),'fixture'))
    with pytest.raises(ValueError,match='STALE'):repo.require_current(p['id'])
    assert repo.get(a['id'])['status']=='STALE'
    assert repo.get(snap['id'])['payload']['task']['task_name']['value']!='Changed library work'
    assert sync(repo,'fixture')[0]['id']!=snap['id']


def test_missing_score_is_interval_not_middle_value(system):
    repo,snap,_=system;result=assess(repo,snap['id'])
    assert result['status']=='INSUFFICIENT_DATA' and result['payload']['score'] is None
    assert 0<result['payload']['coverage']<1
    assert result['payload']['range'][0]<result['payload']['range'][1]
    assert result['payload']['observed_quality'] is None


@pytest.mark.parametrize('value',[-1,101,float('nan'),float('inf')])
def test_scoring_rejects_invalid_values(value):
    with pytest.raises(ValueError):score({'technical.digital_input':{'score':value,'evidence_type':'USER_PROVIDED','rationale':'fixture'}},configuration())


def test_risk_blocks_and_partial_source_never_full_candidate(system):
    repo,snap,_=system;config=configuration()
    criteria={dim+'.'+name:{'score':100,'evidence_type':'USER_PROVIDED','rationale':'fixture evidence'} for dim,names in config['rubric'].items() for name in names}
    result=assess(repo,snap['id'],criteria)
    assert result['payload']['score']==100 and result['payload']['candidate']=='HYBRID_AUTOMATION_CANDIDATE'
    risk={'name':'irreversible write','probability':.1,'impact':5,'detectability':.1,'mitigation':'disable writes','residual_risk':'unresolved'}
    result=assess(repo,snap['id'],criteria,risks=[risk])
    assert result['status']=='BLOCKED_BY_RISK'
    with pytest.raises(ValueError):create_prototype(repo,snap['id'],'library_audit',result['id'])


def test_fixed_economics_requested_by_user():
    result=unit_economics(3600,900,3600,1200,30000,500,1000,1600)
    assert result['time_saving_percent']==pytest.approx(66.6666667)
    assert result['labor_saving_percent']==75
    assert result['human_cost']==30000 and result['target_cost']==8000
    assert result['cost_saving_percent']==pytest.approx(73.3333333)
    assert result['annual_baseline_hours']==1000 and result['annual_remaining_hours']==250
    assert result['baseline_fte']==.625 and result['remaining_fte']==.15625
    assert result['saved_fte']==.46875 and result['annual_direct_economic_saving']==22000000


@pytest.mark.parametrize('value',[None,0])
def test_saving_handles_missing_or_zero_baseline(value):assert saving(value,2) is None


def test_real_process_tool_executes_and_reuses_result_without_changing_source(system):
    repo,snap,state=system;prototype=create_prototype(repo,snap['id'],'library_audit')
    original=repo.db.execute('SELECT value FROM sources').fetchone()[0]
    result=execute(repo,prototype['id'],{'source_ids':['source']},'once')
    assert result['status']=='SUCCEEDED' and result['payload']['step_results']['inspect']['inventory'][0]['source_id']=='source'
    assert result['payload']['elapsed_seconds']>0 and result['payload']['api_cost_usd']==0
    assert execute(repo,prototype['id'],{'source_ids':['source']},'once')['id']==result['id']
    assert repo.legacy('fixture')==state and repo.db.execute('SELECT value FROM sources').fetchone()[0]==original


def test_workflow_denies_unobserved_source_and_unknown_tool(system):
    repo,snap,_=system;p=create_prototype(repo,snap['id'],'library_audit')
    with pytest.raises(ValueError,match='Source'):execute(repo,p['id'],{'source_ids':['invented']},'bad')
    spec=p['payload'];spec['workflow_steps'][0]['tool']='shell';spec['required_tools']=['shell']
    other=repo.put('prototypes','fixture',spec,snapshot_id=snap['id'])
    with pytest.raises(PermissionError):execute(repo,other['id'],{'source_ids':[]},'bad')


def test_invalid_input_and_cycle_are_rejected(system):
    repo,snap,_=system;p=create_prototype(repo,snap['id'],'library_audit')
    with pytest.raises(ValueError):execute(repo,p['id'],{'source_ids':'not a list'},'bad')
    spec=p['payload'];spec['workflow_steps'][0]['depends_on']=['inspect']
    with pytest.raises(ValueError,match='cycle'):Prototype.model_validate(spec)


def test_human_approval_pauses_then_resumes_without_repeating_completed_tool(system):
    repo,snap,_=system;p=create_prototype(repo,snap['id'],'library_audit');spec=p['payload']
    spec['workflow_steps'].append({'step_id':'approve','tool':'human_approval','execution_type':'HUMAN_APPROVAL','depends_on':['inspect']})
    spec['required_tools'].append('human_approval');p=repo.put('prototypes','fixture',spec,snapshot_id=snap['id'])
    first=execute(repo,p['id'],{'source_ids':['source']},'approve')
    assert first['status']=='WAITING_FOR_APPROVAL'
    second=execute(repo,p['id'],{'source_ids':['source']},'approve',{'approve':{'approved':True,'reviewer':'fixture','seconds':10}})
    assert second['id']==first['id'] and second['status']=='SUCCEEDED'
    assert len(second['payload']['step_log'])==1
    assert second['payload']['human_labor'][0]['seconds']==10


def test_existing_paid_budget_cannot_be_bypassed(system):
    repo,snap,_=system;p=create_prototype(repo,snap['id'],'llm_draft')
    inputs={'instruction':'Draft from sources','source_ids':['source']}
    assert dry_run(repo,p['id'],inputs)['status']=='BLOCKED_BY_EXISTING_BUDGET'
    result=execute(repo,p['id'],inputs,'blocked',allow_paid=True)
    assert result['status']=='BLOCKED' and repo.legacy('fixture')['usage']['calls']==0


def test_measurements_cannot_hide_simulation():
    value=baseline();value['evidence_type']='MEASURED'
    with pytest.raises(ValueError):Baseline.model_validate(value)
    with pytest.raises(ValueError):Quantity.model_validate(q(1,'seconds','UNKNOWN'))


def test_csv_import_and_timer_record_are_real_measurement_functions(system):
    import csv,io
    repo,snap,_=system;stream=io.StringIO();writer=csv.DictWriter(stream,fieldnames=['record_json']);writer.writeheader();writer.writerow({'record_json':json.dumps(baseline())})
    records=import_records(repo,snap['id'],stream.getvalue().encode())
    assert len(records)==1 and records[0]['status']=='ASSUMPTION'
    timer=start_timer(repo,snap['id'],'case','Operator','worker','processing');stopped=stop_timer(repo,timer['id'])
    assert stopped['payload']['seconds']>=0
    assert timer_summary(repo,snap['id'],'case')['labor_seconds']==stopped['payload']['seconds']


def test_dataset_prevents_cross_split_leak_and_hides_answers(system):
    repo,snap,_=system;d=dataset(repo,snap)
    assert 'expected' not in cases_for(repo,d['id'],'FINAL')[0]['payload']
    cases=[{'case_id':'one','split':'DEVELOPMENT','inputs':{'same':1},'evidence_type':'SIMULATED'},
        {'case_id':'two','split':'FINAL','inputs':{'same':1},'evidence_type':'SIMULATED'}]
    with pytest.raises(ValueError,match='leak'):create_dataset(repo,snap['id'],'bad',cases,QualityPolicy().model_dump())


def test_quality_hard_gate_overrides_high_score_and_unknown_stays_unknown():
    policy=QualityPolicy().model_dump()
    assert evaluate({'a':1},{'a':1},policy)['accepted'] is None
    r=review();r['gates']['no_critical_error']=False
    result=evaluate({'a':1},{'a':1},policy,r)
    assert result['quality']==1 and result['accepted'] is False
    assert evaluate({'a':1},None,policy,review())['quality'] is None


def test_numeric_and_classification_metrics():
    policy=QualityPolicy(quality_method='numeric',absolute_tolerance=.01).model_dump()
    assert evaluate(10.005,10,policy,review())['accepted'] is True
    assert classification(['a','b','b'],['a','a','b'])['f1_micro']==pytest.approx(2/3)
    assert wilson(0,0) is None and wilson(10,10)[0]<1
    assert paired_bootstrap([(10,5)])['saving_percent_ci'] is None
    assert paired_bootstrap([(10,5),(20,10)])['saving_percent_ci']==[50,50]


def test_failed_costs_intervention_and_repeats_are_not_hidden(system):
    repo,snap,_=system;d=dataset(repo,snap);case=cases_for(repo,d['id'],'FINAL')[0]
    answer=next(c['payload']['expected'] for c in cases_for(repo,d['id'],'FINAL',True) if c['id']==case['id'])
    m=measurement(case,'AI_ONLY');m.update(status='FAILED',api_cost=5)
    record_result(repo,d['id'],case['payload']['case_id'],'AI_ONLY',m,answer,review(),repeat=0)
    m=measurement(case,'AI_ONLY');m['api_cost']=3
    record_result(repo,d['id'],case['payload']['case_id'],'AI_ONLY',m,answer,review(),repeat=1)
    result=compare(repo,d['id'])['payload'];ai=result['arms']['AI_ONLY']
    assert ai['independent_cases']==1 and ai['executions']==2
    assert ai['effective_cost_per_accepted_output']==8
    assert ai['case_acceptance_ci'][0]==0
    assert result['decisions']['AI_ONLY']=='INSUFFICIENT_VALIDATION'


def test_zero_accepted_output_returns_unknown_cost_per_output(system):
    repo,snap,_=system;d=dataset(repo,snap);case=cases_for(repo,d['id'],'FINAL')[0]
    record_result(repo,d['id'],case['payload']['case_id'],'AI_ONLY',measurement(case,'AI_ONLY'),{'wrong':1},review())
    assert compare(repo,d['id'])['payload']['arms']['AI_ONLY']['effective_cost_per_accepted_output'] is None


def test_same_repetition_is_immutable_and_input_version_must_match(system):
    repo,snap,_=system;d=dataset(repo,snap);case=cases_for(repo,d['id'],'FINAL')[0];m=measurement(case,'AI_ONLY')
    first=record_result(repo,d['id'],case['payload']['case_id'],'AI_ONLY',m,{'ok':0},review())
    assert record_result(repo,d['id'],case['payload']['case_id'],'AI_ONLY',m,{'ok':0},review())['id']==first['id']
    m['api_cost']=1
    with pytest.raises(ValueError,match='immutable'):record_result(repo,d['id'],case['payload']['case_id'],'AI_ONLY',m,{'ok':0},review())
    m['input_hash']='wrong'
    with pytest.raises(ValueError,match='input version'):record_result(repo,d['id'],case['payload']['case_id'],'AI_ONLY',m,{},review(),repeat=1)


def test_synthetic_complete_experiment_stays_unverified(system):
    repo,snap,_=system;d=dataset(repo,snap,4)
    for case in cases_for(repo,d['id'],'FINAL'):
        i=int(case['payload']['case_id'][4:])
        for arm in ('HUMAN_ONLY','HUMAN_AI_HYBRID'):
            record_result(repo,d['id'],case['payload']['case_id'],arm,measurement(case,arm),{'ok':i},review())
    report=compare(repo,d['id'])['payload']
    assert report['decisions']['HUMAN_AI_HYBRID']=='INSUFFICIENT_VALIDATION'
    assert report['paired']['HUMAN_AI_HYBRID']['labor_seconds']['saving_percent']==75


def test_no_baseline_means_unknown_organization_not_zero_savings(system):
    repo,_,_=system;r=create_scenario(repo,'fixture','INTEGRATED_ORGANIZATION',[],{'currency':'KRW'})
    assert r['status']=='PARTIAL' and r['payload']['required_fte'] is None
    assert r['payload']['economics']['annual_economic_capacity_saving'] is None
    assert r['payload']['task_rows'][0]['mode']=='UNVERIFIED'


def test_organization_keeps_unverified_human_work_and_costs_unknown(system):
    repo,snap,_=system;register(repo,snap['id'],baseline('RECORDED'))
    capacities=[{'role':'Operator','department':'Fixture Department','workdays':200,'hours_per_day':8,'utilization':1,'source':'fixture'}]
    r=create_scenario(repo,'fixture','HUMAN_AI_COLLABORATION',capacities,{'currency':'KRW','management_labor':[]})['payload']
    assert r['required_fte']==.625 and r['task_rows'][0]['mode']=='HUMAN_ONLY'
    assert r['economics']['annual_post_cost'] is None


def test_exploratory_fixed_fte_is_separate_from_verified_company_result(system):
    repo,snap,_=system;register(repo,snap['id'],baseline())
    capacities=[{'role':'Operator','department':'Fixture Department','workdays':200,'hours_per_day':8,'utilization':1,'source':'fixture'}]
    options={'currency':'KRW','assumptions':['Synthetic economics fixture'],'management_labor':[],
        'exploratory_targets':{snap['payload']['task']['task_id']:{'labor_seconds':900,'cost':8000,'role_seconds':{'Operator':900}}}}
    for key in ('baseline_operating_cost','management_cost','infrastructure_cost','maintenance_cost','other_operating_cost','deployment_cost'):
        options[key]=q(0,'KRW')
    result=create_scenario(repo,'fixture','EXPLORATORY_ASSUMPTIONS',capacities,options)['payload']
    assert result['required_fte']==.15625 and result['saved_capacity_fte']==.46875
    assert result['economics']['annual_economic_capacity_saving']==22000000
    assert result['economics']['realizable_cash_saving'] is None and result['basis']=='ESTIMATED'
    with pytest.raises(ValueError):create_scenario(repo,'fixture','CONSERVATIVE_AI',capacities,options)


def test_economics_cash_and_capacity_are_different_and_no_fake_payback():
    assert economic_summary(100,110,20)['payback_months'] is None
    assert economic_summary(100,50,100)['payback_months']==24
    assert economic_summary(100,50,100)['realizable_cash_saving'] is None


def test_dependency_cycles_block_scenario_planning():
    snapshots=[{'task':{'task_id':'a'}},{'task':{'task_id':'b'}}]
    edges=[{'before':'a','after':'b','evidence_type':'RECORDED'},{'before':'b','after':'a','evidence_type':'RECORDED'}]
    assert dependency_report(snapshots,edges)['status']=='BLOCKED_CYCLE'


def test_masked_exports_are_on_demand_and_excel_formula_safe(system):
    from knowledge_engine.automation.reporting import export
    from knowledge_engine.automation.tools import spreadsheet_safe
    repo,_,_=system
    assert json.loads(export(repo,'fixture'))['source_run_id']=='fixture'
    assert export(repo,'fixture','xlsx').startswith(b'PK')
    assert export(repo,'fixture','csv').startswith(b'\xef\xbb\xbf')
    assert spreadsheet_safe('=WEBSERVICE("secret")').startswith("'")


def test_verified_fixture_pipeline_can_feed_role_workload_without_double_counting(system):
    """RECORDED tags here are fixture simulation of verified logs; isolated temporary DB only."""
    repo,snap,_=system;d=dataset(repo,snap,4,evidence='RECORDED',full_task=True)
    for case in cases_for(repo,d['id'],'FINAL',True):
        for arm in ('HUMAN_ONLY','HUMAN_AI_HYBRID'):
            record_result(repo,d['id'],case['payload']['case_id'],arm,measurement(case,arm,'RECORDED'),case['payload']['expected'],review())
    metric=compare(repo,d['id']);assert metric['payload']['decisions']['HUMAN_AI_HYBRID']=='VERIFIED_HYBRID_AUTOMATION'
    register(repo,snap['id'],baseline('RECORDED'))
    capacities=[{'role':'Operator','department':'Fixture Department','workdays':200,'hours_per_day':8,'utilization':1,'source':'fixture'}]
    options={'currency':'KRW','management_labor':[]}
    for key in ('baseline_operating_cost','management_cost','infrastructure_cost','maintenance_cost','other_operating_cost','deployment_cost'):
        options[key]=q(0,'KRW','RECORDED')
    result=create_scenario(repo,'fixture','HUMAN_AI_COLLABORATION',capacities,options)
    assert result['payload']['task_rows'][0]['mode']=='HUMAN_AI_HYBRID'
    assert result['payload']['required_fte']==.15625
    assert result['payload']['economics']['annual_economic_capacity_saving']==22000000
    assert result['payload']['economics']['realizable_cash_saving'] is None


def test_workflow_timeout_and_failed_attempts_are_retained(system):
    repo,snap,_=system;p=create_prototype(repo,snap['id'],'library_audit');spec=p['payload'];spec['timeout_seconds']=.0001
    p=repo.put('prototypes','fixture',spec,snapshot_id=snap['id'])
    result=execute(repo,p['id'],{'source_ids':['source']},'tiny-deadline')
    assert result['status']=='TIMEOUT' and result['payload']['error']


def test_parallel_workflow_branch_and_schema_validation(system):
    from knowledge_engine.automation.workflow import save_spec
    repo,snap,_=system;p=create_prototype(repo,snap['id'],'library_audit');spec=p['payload']
    spec['workflow_steps']=[{'step_id':'one','tool':'calculate','execution_type':'DETERMINISTIC_CODE','arguments':{'values':[1,2],'operation':'sum'}},
        {'step_id':'two','tool':'calculate','execution_type':'DETERMINISTIC_CODE','arguments':{'values':[4,5],'operation':'sum'}},
        {'step_id':'three','tool':'report','execution_type':'DETERMINISTIC_CODE','depends_on':['one','two'],
            'condition':{'step':'one','field':'result','equals':'different'}}]
    spec['required_tools']=['calculate','report'];p=save_spec(repo,snap['id'],spec)
    result=execute(repo,p['id'],{'source_ids':[]},'parallel')
    assert result['status']=='SUCCEEDED'
    assert result['payload']['step_results']['one']['result']=='3'
    assert result['payload']['step_results']['two']['result']=='9'
    assert result['payload']['step_results']['three']['skipped'] is True
    assert result['payload']['elapsed_seconds']>=max(s['seconds'] for s in result['payload']['step_log'])


def test_new_source_version_invalidates_old_benchmark(system):
    repo,snap,_=system;d=dataset(repo,snap,evidence='RECORDED')
    raw=json.loads(repo.db.execute("SELECT value FROM sources WHERE id='source'").fetchone()[0]);raw['content_hash']='changed'
    with repo.db:repo.db.execute("UPDATE sources SET value=? WHERE id='source'",(json.dumps(raw),))
    with pytest.raises(ValueError,match='STALE'):cases_for(repo,d['id'],'FINAL')


def test_minimum_role_capacity_and_peak_constraints(system):
    repo,snap,_=system;register(repo,snap['id'],baseline('RECORDED'))
    capacities=[{'role':'Operator','department':'Fixture Department','workdays':200,'hours_per_day':8,'utilization':1,
        'minimum_fte':1,'peak_fte':1.5,'available_fte':1,'source':'fixture'}]
    result=create_scenario(repo,'fixture','BASELINE',capacities,{'currency':'KRW'})
    assert result['status']=='BLOCKED' and result['payload']['required_fte']==1.5


def test_activity_change_is_detected_without_manual_snapshot_sync(system):
    repo,snap,state=system
    state['analyses']['chunk']['result']['task_signals'][0]['activity']['value']='Changed activity'
    with repo.db:repo.db.execute('UPDATE runs SET value=? WHERE id=?',(json.dumps(state),'fixture'))
    with pytest.raises(ValueError,match='STALE'):repo.require_current(snap['id'])


def test_final_cases_cannot_reappear_as_development_in_another_dataset(system):
    repo,snap,_=system;dataset(repo,snap)
    cases=[{'case_id':'exposed','split':'DEVELOPMENT','inputs':{'index':0},'evidence_type':'SIMULATED'}]
    with pytest.raises(ValueError,match='leakage'):create_dataset(repo,snap['id'],'other',cases,QualityPolicy().model_dump())


def test_separate_llm_judge_preserves_existing_budget_block(system):
    from knowledge_engine.benchmarking.semantic_review import review_execution
    repo,snap,state=system;p=create_prototype(repo,snap['id'],'library_audit');inputs={'source_ids':['source']}
    execution=execute(repo,p['id'],inputs,'judge-fixture')
    d=create_dataset(repo,snap['id'],'independent judge',[{'case_id':'public','split':'VALIDATION','inputs':inputs,
        'evidence_type':'RECORDED','source_ids':['source'],'privacy_status':'PUBLIC'}],QualityPolicy(quality_method='llm_rubric').model_dump())
    from knowledge_engine.providers import BudgetStop
    with pytest.raises(BudgetStop,match='waiting for budget'):review_execution(repo,d['id'],'public',execution['id'])
    assert repo.legacy('fixture')==state
