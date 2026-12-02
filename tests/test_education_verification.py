from copy import deepcopy
import json
import pytest
from streamlit.testing.v1 import AppTest
from knowledge_engine.education_agent import SESSIONS,history,execute
from knowledge_engine.education_verification import run_verification,verifications
from test_education_agent import saved_store,source_documents


def table_snapshot(store):
    tables=['runs','sources','source_versions','education_board','education_executions','education_measurements','education_reports']
    return {t:store.db.execute('SELECT * FROM '+t).fetchall() for t in tables}


def test_suite_executes_all_cases_without_touching_real_data(saved_store):
    execute(saved_store,SESSIONS[0],team_schedule=True)
    before=table_snapshot(saved_store)
    result=run_verification(saved_store,SESSIONS[0])
    assert result['counts']=={'PASS':12,'FAIL':0,'NOT_RUN':0}
    assert table_snapshot(saved_store)==before
    assert result['api']=={'calls':0,'cost_usd':0}
    assert result['human_exception_rate'] is None and result['human_seconds'] is None
    assert result['synthetic_test'] and not result['company_observation']
    assert len(result['engine_sha256'])==64
    cases={r['case_id']:r for r in result['results']}
    assert cases['storage']['actual_status']=='FAILED' and cases['storage']['actual_posts']==0
    assert cases['storage']['execution_records']==1
    assert cases['repeat']['execution_records']==2 and cases['repeat']['actual_posts']==1
    assert cases['mixed']['input_snapshot']['fields']['practice'][0]['session_ids']==[SESSIONS[1]]
    assert all(r['actual_posts']==0 for r in result['results'] if r['fault_injected'])
    assert verifications(saved_store)==[result]


def test_no_official_times_leaves_all_cases_unrun(saved_store):
    value=run_verification(saved_store,SESSIONS[0],team_schedule=False)
    assert value['counts']=={'PASS':0,'FAIL':0,'NOT_RUN':12}
    assert value['baseline_blockers'] and all('시각' in r for r in value['baseline_blockers'])
    assert not history(saved_store)[0] and not history(saved_store)[1]


def test_missing_baseline_data_does_not_make_negative_cases_vacuously_pass(saved_store):
    saved_store.documents=lambda:[]
    value=run_verification(saved_store,SESSIONS[0])
    assert value['counts']['PASS']==0 and value['counts']['NOT_RUN']==12


def test_missing_foreign_material_is_not_invented(saved_store):
    docs=source_documents(True)
    repo=next(d for d in docs if d.source_id=='repo')
    repo.segments[0].text=repo.segments[0].text.replace('| `Dockerfile` | 12 | Docker |','')
    saved_store.documents=lambda:deepcopy(docs)
    value=run_verification(saved_store,SESSIONS[0])
    assert value['counts']=={'PASS':10,'FAIL':0,'NOT_RUN':2}
    assert all(r['status']=='NOT_RUN' for r in value['results'] if r['case_id'] in ('mixed','forged'))


def test_suite_detects_wrong_executor_outcome(saved_store,monkeypatch):
    from knowledge_engine import education_verification as target
    real=target.execute
    def wrong(*args,**kwargs):
        result=real(*args,**kwargs)
        if result['status']=='HELD':result['status']='READY'
        return result
    monkeypatch.setattr(target,'execute',wrong)
    value=run_verification(saved_store,SESSIONS[0])
    assert value['counts']['FAIL']==9
    assert value['counts']['PASS']==3


@pytest.mark.parametrize('sid,team', [('not-a-session',True),(SESSIONS[0],1),(SESSIONS[0],'true')])
def test_invalid_scope_rejected(saved_store,sid,team):
    with pytest.raises(ValueError):run_verification(saved_store,sid,team_schedule=team)


def test_saved_snapshot_and_scope_survive_reopen(saved_store):
    from knowledge_engine.storage import Store
    first=run_verification(saved_store,SESSIONS[1])
    run_verification(saved_store,SESSIONS[0])
    again=Store(saved_store.s,saved_store.run_id)
    try:
        values=verifications(again)
        assert len(values)==2 and values[-1]==first
        assert all(v['kind']=='isolated_fault_injection' for v in values)
    finally:again.db.close()
    other=Store(saved_store.s,'another_run')
    try:assert verifications(other)==[]
    finally:other.db.close()


def test_ui_explicit_run_and_download(saved_store,tmp_path):
    code="""import streamlit as st
from config import Settings
from knowledge_engine.storage import Store
from frontend.education_verification_ui import render_verification
store=Store(Settings(overrides={'SQLITE_PATH':DB,'DATA_DIR':DATA}),'test_run')
render_verification(store)
""".replace('DB',repr(str(saved_store.s.path('SQLITE_PATH','./data/knowledge.db')))).replace('DATA}',repr(str(saved_store.s.path('DATA_DIR','./data')))+'}')
    screen=tmp_path/'screen.py';screen.write_text(code,encoding='utf-8')
    app=AppTest.from_file(str(screen)).run(timeout=30)
    assert not app.exception and not verifications(saved_store)
    app.button[0].click().run(timeout=30)
    assert not app.exception
    assert any('통과 12건' in x.value for x in app.markdown)
    assert len(verifications(saved_store))==1
    app.run(timeout=30)
    assert len(verifications(saved_store))==1
    app.checkbox[0].uncheck().run()
    app.button[0].click().run(timeout=30)
    assert not app.exception
    assert any('시험하지 않음 12건' in x.value for x in app.markdown)
