import json
import pytest
from config import Settings
from knowledge_engine.storage import Store
from knowledge_engine.education_agent import TASK_ID,init_tables
from knowledge_engine.education_examples import seed_examples,load_examples,example_report


@pytest.fixture
def example_store(tmp_path):
    store=Store(Settings(overrides={'SQLITE_PATH':str(tmp_path/'db'),'DATA_DIR':str(tmp_path/'data')}),'examples_run')
    store.save_run({'root_url':'https://example.com','tasks':[]});init_tables(store)
    yield store
    store.db.close()


def test_examples_are_idempotent_ordered_and_separate_from_real_records(example_store):
    before=example_store.load_run();first=seed_examples(example_store);second=seed_examples(example_store)
    assert first==second and len(first)==4
    assert [e['title'][0] for e in first]==['A','B','C','D']
    assert all(e['kind']=='synthetic_example' and not e['human_performed'] for e in first)
    assert example_store.load_run()==before
    for table in ('education_executions','education_board','education_measurements','education_reports'):
        assert example_store.db.execute('SELECT count(*) FROM '+table).fetchone()[0]==0
    other=Store(example_store.s,'other_run')
    try:assert load_examples(other)==[]
    finally:other.db.close()


def test_improvement_and_quality_tradeoff_examples(example_store):
    rows=seed_examples(example_store)
    good=example_report(rows[0]);poor=example_report(rows[1])
    assert good['comparison']['metrics']['human_seconds_saved']==720
    assert good['comparison']['metrics']['cost_saved_krw']==3800
    assert good['comparison']['metrics']['accuracy_delta_pp']==0
    assert poor['comparison']['metrics']['accuracy_delta_pp']==-20
    assert poor['comparison']['metrics']['exception_delta_pp']==-50
    assert any('정확률' in x for x in poor['interpretation'])
    assert all(report['comparison']['demo'] and report['comparison']['observation_kind']=='synthetic_example' for report in (good,poor))


def test_bad_outcome_and_missing_values_are_not_hidden(example_store):
    rows=seed_examples(example_store)
    bad=example_report(rows[2]);partial=example_report(rows[3])
    assert bad['comparison']['metrics']['human_seconds_saved']==-300
    assert bad['comparison']['metrics']['cost_saved_krw']==-2500
    assert partial['comparison']['status']=='PARTIAL'
    assert partial['comparison']['metrics']['cost_saved_krw'] is None
    assert partial['comparison']['metrics']['ai_rate_percent'] is None
    assert any('미측정' in note for note in partial['interpretation'])


def test_example_exports_are_explicit_and_do_not_invent_api_usage_or_staff(example_store):
    example=seed_examples(example_store)[0]
    empty=example_report(example)
    assert empty['projection']['annual_hours_saved'] is None
    report=example_report(example,30,1600)
    assert report['projection']['annual_hours_saved']==6
    assert report['projection']['annual_cost_saved_krw']==114000
    assert report['projection']['headcount_reduction'] is None
    assert not report['human_performed'] and not report['company_observation']
    assert report['hypothetical_execution']['elapsed_seconds'] is None
    assert report['hypothetical_execution']['api']['cost_usd'] is None
    assert json.loads(json.dumps(report,ensure_ascii=False))['kind']=='synthetic_example'


def test_examples_survive_reopening_store(example_store):
    expected=seed_examples(example_store)
    reopened=Store(example_store.s,example_store.run_id)
    try:assert load_examples(reopened)==expected
    finally:reopened.db.close()


def test_existing_streamlit_entrypoint_can_open_all_example_cases(example_store,monkeypatch):
    from streamlit.testing.v1 import AppTest
    import frontend.simple_app as ui
    monkeypatch.setattr(ui,'Settings',lambda:example_store.s)
    monkeypatch.setattr(ui,'read_job',lambda settings:{})
    state=example_store.load_run();state['tasks']=[{'task_id':TASK_ID,
        'task_name':{'value':'사내 AI 정기 교육 및 실습 운영','status':'FACT'},'department_name':'교육·지식관리부'}]
    example_store.save_run(state)
    app=AppTest.from_file('frontend/app.py',default_timeout=30).run()
    app.button(key='open_education_lab').click().run()
    assert not app.exception and any(t.label=='비교 예시' for t in app.tabs)
    app.button(key='edu_seed_examples').click().run()
    assert not app.exception and len(load_examples(example_store))==4
    for example in load_examples(example_store):
        app.selectbox(key='edu_example_case').set_value(example).run()
        assert not app.exception
        assert any('합성 예시' in warning.value for warning in app.warning)
    app.button(key='edu_seed_examples').click().run()
    assert not app.exception and len(load_examples(example_store))==4
    app.number_input(key='example_annual_runs').set_value(30)
    app.number_input(key='example_annual_hours').set_value(1600.0).run()
    assert not app.exception
