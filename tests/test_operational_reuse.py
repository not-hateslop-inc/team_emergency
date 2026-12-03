from copy import deepcopy
import json
import pytest
from test_transition_mvp import system
from test_guided_results import support_library
from knowledge_engine.automation import operational as op
from knowledge_engine.automation.repository import signature
from knowledge_engine.storage import digest


def add_second_task(repo):
    state=repo.legacy('fixture');task=deepcopy(state['tasks'][0])
    signal=deepcopy(state['analyses']['chunk']['result']['task_signals'][0])
    state['analyses']['chunk']['result']['task_signals'].append(signal)
    aid='chunk:1';task['task_id']='task_'+digest(aid)[:16];task['task_name']['value']='두 번째 교육 자료 점검'
    state['tasks'].append(task);state['task_groups'].append({'name':task['task_name']['value'],'signal_ids':[aid],'merge_reason':'fixture'})
    with repo.db:repo.db.execute('UPDATE runs SET value=? WHERE id=?',(json.dumps(state),'fixture'))
    return task['task_id']


def track(monkeypatch):
    evaluated=[];executed=[];evaluate=op.evaluate_task;run=op.run_target
    def evaluating(repo,snapshot,*args,**kwargs):
        evaluated.append(snapshot['payload']['task']['task_id']);return evaluate(repo,snapshot,*args,**kwargs)
    def running(repo,snapshot,*args,**kwargs):
        executed.append(snapshot['payload']['task']['task_id']);return run(repo,snapshot,*args,**kwargs)
    monkeypatch.setattr(op,'evaluate_task',evaluating);monkeypatch.setattr(op,'run_target',running)
    return evaluated,executed


def setup_two(system):
    repo,_,state=system;support_library(repo,state);second=add_second_task(repo)
    return repo,second,op.complete_company(repo,'fixture')


def test_unchanged_report_skips_all_evaluation_and_execution(system,monkeypatch):
    repo,second,first=setup_two(system);evaluated,executed=track(monkeypatch)
    assert op.complete_company(repo,'fixture')['id']==first['id']
    assert evaluated==executed==[]


def test_selected_rerun_preserves_other_records_and_rebuilds_company_totals(system,monkeypatch):
    repo,second,first=setup_two(system);evaluated,executed=track(monkeypatch)
    old={r['payload']['task_id']:r for r in op.comparison_rows(repo,first)}
    result=op.complete_company(repo,'fixture',force_task_ids={second})
    new={r['payload']['task_id']:r for r in op.comparison_rows(repo,result)}
    assert evaluated==executed==[second]
    for tid in old:
        if tid!=second:assert new[tid]['id']==old[tid]['id']
        else:assert new[tid]['payload']['execution_ids']!=old[tid]['payload']['execution_ids']
    assert result['payload']['task_count']==2 and result['payload']['execution_count']==2
    assert result['payload']['validated_execution_count']==2 and result['payload']['activity_count']==2
    assert result['payload']['cash_saving'] is None
    assert all(repo.get(e)['status']=='SUCCEEDED' for r in old.values() for e in r['payload']['execution_ids'])


@pytest.mark.parametrize('change',['task','profile','activity','source','policy','implementation','invalidate'])
def test_changed_inputs_never_reuse_old_company_results(system,monkeypatch,change):
    repo,second,first=setup_two(system)
    state=repo.legacy('fixture')
    if change=='task':state['tasks'][0]['definition_and_purpose']['value']+=' changed'
    elif change=='profile':
        from knowledge_engine.standard_profiles import task_signature
        task=state['tasks'][0];state['standard_task_profiles']={task['task_id']:{'task_signature':task_signature(task),'result':{'decision_criteria':{'status':'FACT','value':'updated'}}}}
    elif change=='activity':state['analyses']['chunk']['result']['task_signals'][0]['trigger']['value']+=' changed'
    elif change=='source':
        row=repo.db.execute("SELECT value FROM sources WHERE id='source'").fetchone();doc=json.loads(row[0]);doc['content_hash']='changed-version'
        with repo.db:repo.db.execute("UPDATE sources SET value=? WHERE id='source'",(json.dumps(doc),))
    elif change=='policy':
        original=op.policy
        monkeypatch.setattr(op,'policy',lambda:{**original(),'version':'changed-policy'})
    elif change=='implementation':monkeypatch.setattr(op,'implementation_version',lambda:'changed-code')
    else:repo.invalidate(op.comparison_rows(repo,first)[0]['payload']['execution_ids'][0])
    if change in ('task','profile','activity'):
        with repo.db:repo.db.execute('UPDATE runs SET value=? WHERE id=?',(json.dumps(state),'fixture'))
    evaluated,executed=track(monkeypatch)
    op.complete_company(repo,'fixture',force_task_ids={second})
    assert len(evaluated)==2 and set(evaluated)=={t['task_id'] for t in state['tasks']}


def test_force_all_bypasses_reuse(system,monkeypatch):
    repo,second,first=setup_two(system);evaluated,executed=track(monkeypatch)
    op.complete_company(repo,'fixture',force=True)
    assert len(evaluated)==len(executed)==2


def test_invalid_selected_task_is_rejected(system):
    repo,_,_=system
    with pytest.raises(ValueError,match='Unknown selected task'):op.complete_company(repo,'fixture',force_task_ids={'missing'})
