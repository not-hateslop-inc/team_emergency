from copy import deepcopy
import json
import pytest
from test_transition_mvp import system
from test_guided_results import support_library
from knowledge_engine.automation import adoption as flow
from knowledge_engine.automation import operational as op


def prepared(system):
    repo,_,state=system;support_library(repo,state)
    tid=repo.legacy('fixture')['tasks'][0]['task_id']
    flow.select_scenario(repo,'fixture',tid,'hybrid')
    return repo,tid


def choose(repo,assessment,**kwargs):
    return flow.save_decision(repo,assessment['id'],'library',30,10,basis='SIMULATED',confirmed=True,note='설명용 가정. 자료 최신성과 결과 검수는 사람이 확인',**kwargs)


def test_assessment_and_review_never_execute_tools(system,monkeypatch):
    repo,tid=prepared(system)
    monkeypatch.setattr(op,'run_target',lambda *a,**kw:pytest.fail('Review must not run tools'))
    a=flow.evaluate(repo,'fixture',tid);decision=choose(repo,a)
    assert a['payload']['stage']=='ASSESSED_NOT_EXECUTED'
    assert decision['payload']['stage']=='REVIEWED_NOT_EXECUTED'
    assert repo.list('fixture','execution_results')==[] and repo.list('fixture','prototypes')==[]
    assert repo.list('fixture','measurement_records')==[]
    assert flow.current_assessment(repo,'fixture',tid)['id']==a['id']
    assert flow.current_decision(repo,a)['id']==decision['id']


def test_explicit_trial_runs_only_selected_target_and_is_idempotent(system,monkeypatch):
    repo,tid=prepared(system);a=flow.evaluate(repo,'fixture',tid);decision=choose(repo,a)
    before=deepcopy(repo.legacy('fixture'));calls=[];run=op.run_target
    def tracked(*args,**kwargs):calls.append(args[3]['capability']);return run(*args,**kwargs)
    monkeypatch.setattr(op,'run_target',tracked)
    trial=flow.execute_selected(repo,decision['id'])
    assert trial['status']=='COMPLETE' and calls==['library']
    assert flow.execute_selected(repo,decision['id'])['id']==trial['id'] and calls==['library']
    assert trial['payload']['whole_task_automated'] is False
    assert trial['payload']['expected_effect_snapshot']['company_observation'] is False
    assert repo.legacy('fixture')==before and not repo.list('fixture','measurement_records')


@pytest.mark.parametrize('change',['source','definition','policy','tools'])
def test_changed_review_inputs_block_execution_before_tool_call(system,monkeypatch,change):
    repo,tid=prepared(system);a=flow.evaluate(repo,'fixture',tid);decision=choose(repo,a)
    if change=='source':
        d=json.loads(repo.db.execute("SELECT value FROM sources WHERE id='source'").fetchone()[0]);d['content_hash']='new'
        with repo.db:repo.db.execute("UPDATE sources SET value=? WHERE id='source'",(json.dumps(d),))
    elif change=='definition':
        state=repo.legacy('fixture');state['tasks'][0]['definition_and_purpose']['value']+=' changed'
        with repo.db:repo.db.execute('UPDATE runs SET value=? WHERE id=?',(json.dumps(state),'fixture'))
    elif change=='policy':
        original=op.policy;monkeypatch.setattr(op,'policy',lambda:{**original(),'version':'new'})
    else:monkeypatch.setattr(flow,'implementation_version',lambda:'new')
    monkeypatch.setattr(op,'run_target',lambda *a,**kw:pytest.fail('Stale selection must never execute'))
    assert flow.current_assessment(repo,'fixture',tid) is None
    with pytest.raises(ValueError):flow.execute_selected(repo,decision['id'])


@pytest.mark.parametrize('confirmed,note,cap',[(False,'reason','library'),(True,'','library'),(True,'reason','finance')])
def test_review_requires_confirmation_reason_and_supported_scope(system,confirmed,note,cap):
    repo,tid=prepared(system);a=flow.evaluate(repo,'fixture',tid)
    with pytest.raises(ValueError):flow.save_decision(repo,a['id'],cap,30,10,basis='SIMULATED',confirmed=confirmed,note=note)
    assert not repo.list('fixture','execution_results')


def test_no_assessment_cannot_be_used_as_a_review(system):
    repo,_,_=system
    with pytest.raises(ValueError):flow.execute_selected(repo,repo.list('fixture','task_snapshots')[0]['id'])


@pytest.mark.parametrize('a,b,basis',[(None,None,'ESTIMATED'),(0,0,'SIMULATED'),(10,20,'SIMULATED')])
def test_expected_unknown_zero_and_negative_difference_are_separate(a,b,basis):
    v=flow.expected_effect(a,b,basis)
    assert v['assumed_difference_seconds']==(None if a is None else (a-b)*60)
    assert v['cost_saving'] is None and v['quality']=='미측정' and not v['company_observation']


@pytest.mark.parametrize('a,b,basis',[(-1,2,'SIMULATED'),(float('nan'),2,'SIMULATED'),(True,2,'ESTIMATED'),(1,2,'MEASURED'),(1e308,2,'ESTIMATED')])
def test_invalid_or_falsely_measured_expected_values_rejected(a,b,basis):
    with pytest.raises(ValueError):flow.expected_effect(a,b,basis)


def test_repeat_review_is_same_choice_and_invalidation_is_not_reused(system):
    repo,tid=prepared(system);a=flow.evaluate(repo,'fixture',tid);decision=choose(repo,a)
    assert choose(repo,a)['id']==decision['id']
    trial=flow.execute_selected(repo,decision['id']);repo.invalidate(trial['id'])
    with pytest.raises(ValueError):flow.execute_selected(repo,decision['id'])



def test_baseline_is_required_and_scenario_change_invalidates_old_review(system,monkeypatch):
    repo,_,_=system;tid=repo.legacy('fixture')['tasks'][0]['task_id']
    with pytest.raises(ValueError):flow.evaluate(repo,'fixture',tid)
    support_library(repo,repo.legacy('fixture'));flow.select_scenario(repo,'fixture',tid,'hybrid')
    a=flow.evaluate(repo,'fixture',tid);d=choose(repo,a)
    flow.select_scenario(repo,'fixture',tid,'human_favored')
    assert flow.current_assessment(repo,'fixture',tid) is None
    monkeypatch.setattr(op,'run_target',lambda *a,**kw:pytest.fail('Changed scenario must block execution'))
    with pytest.raises(ValueError):flow.execute_selected(repo,d['id'])


@pytest.mark.parametrize('name,mode',[('human_favored','HUMAN_ONLY'),('automation_favored','MOSTLY_AUTOMATED_ACTIVITY'),('hybrid','HUMAN_TOOL_HYBRID')])
def test_three_scenarios_use_assumptions_not_tool_calls(system,name,mode):
    repo,tid=prepared(system);flow.select_scenario(repo,'fixture',tid,name)
    a=flow.evaluate(repo,'fixture',tid)
    assert a['payload']['scenario_recommendation']['mode']==mode
    assert not repo.list('fixture','execution_results')
    assert a['payload']['scenario_snapshot']['basis']=='SIMULATED'
    # Recommendations depend on conditions, not a forced label.
    altered={**flow.SCENARIOS[name],'manual_minutes':1,'assisted_minutes':50}
    assert flow.recommend(altered,True)['mode']=='HUMAN_ONLY'
    assert flow.recommend(flow.SCENARIOS[name],False)['mode']=='HUMAN_ONLY'



def test_historical_report_survives_task_removal_and_escapes_user_text(system):
    repo,tid=prepared(system);a=flow.evaluate(repo,'fixture',tid);d=choose(repo,a);trial=flow.execute_selected(repo,d['id'])
    state=repo.legacy('fixture');state['tasks']=[]
    with repo.db:repo.db.execute('UPDATE runs SET value=? WHERE id=?',(json.dumps(state),'fixture'))
    report=flow.trial_report(repo,trial['id']);assert report['historical_selection']
    report['review_note']='<script>bad()</script>'
    html=flow.report_html(report)
    assert '<script>' not in html and '&lt;script&gt;' in html
    assert report['actual_human_time'] is None



def test_tool_setup_failure_is_saved_and_never_reported_as_success(system,monkeypatch):
    repo,tid=prepared(system);a=flow.evaluate(repo,'fixture',tid);d=choose(repo,a)
    def fail(*args,**kwargs):raise RuntimeError('synthetic tool setup failure')
    monkeypatch.setattr(op,'run_target',fail)
    trial=flow.execute_selected(repo,d['id'])
    assert trial['status']=='FAILED' and trial['payload']['execution_ids']==[]
    assert trial['payload']['stage']=='TRIAL_FAILED' and not trial['payload']['whole_task_automated']
    assert flow.execute_selected(repo,d['id'])['id']==trial['id']
    report=flow.trial_report(repo,trial['id'])
    assert report['comparison'] is None and report['actual_cost_saving'] is None
