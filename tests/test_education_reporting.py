from copy import deepcopy
import pytest
from config import Settings
from knowledge_engine.storage import Store
from knowledge_engine.education_agent import execute,SESSIONS,save_measurement,measurements,demo_inputs,history,TASK_ID
from knowledge_engine.education_reporting import comparison,projection,readiness,save_report,saved_reports


@pytest.fixture
def report_store(tmp_path):
    store=Store(Settings(overrides={'SQLITE_PATH':str(tmp_path/'db'),'DATA_DIR':str(tmp_path/'data')}),'report_run')
    store.save_run({'root_url':'https://example.com','tasks':[]})
    yield store
    store.db.close()


def observed(store,record,**overrides):
    values={'manual_seconds':600,'ai_human_seconds':120,'manual_cost_krw':1000,'ai_cost_krw':400,
            'manual_reviewed_items':10,'manual_correct_items':8,'reviewed_items':10,'correct_items':9,
            'manual_exception_cases':4,'manual_handled_exceptions':2,'ai_exception_cases':4,'ai_handled_exceptions':3}
    values.update(overrides)
    return save_measurement(store,record['execution_id'],values,'테스트 합성 관측. 실측 아님',
        scope='동일한 시연 회차·입력·공지 검수 10항목',same_scope_confirmed=True)


def test_comparison_uses_matching_observation_and_separates_program_time(report_store):
    record=execute(report_store,SESSIONS[0],demo=True)
    result=comparison(record,observed(report_store,record));m=result['metrics']
    assert result['status']=='MEASURED' and result['demo']
    assert m['human_seconds_saved']==480 and m['human_time_reduction_percent']==80
    assert m['cost_saved_krw']==600 and m['cost_reduction_percent']==60
    assert m['accuracy_delta_pp']==10 and m['exception_delta_pp']==25
    assert result['program_elapsed_seconds']==record['elapsed_seconds']


def test_missing_measurements_are_never_zero_or_merged(report_store):
    record=execute(report_store,SESSIONS[0],demo=True)
    observed(report_store,record)
    partial=save_measurement(report_store,record['execution_id'],{'manual_seconds':600},'별도 관측',
                             scope='동일 조건',same_scope_confirmed=True)
    result=comparison(record,partial)
    assert result['metrics']['human_seconds_saved'] is None and result['metrics']['ai_human_seconds'] is None
    assert comparison(record)['status']=='WAITING'


def test_legacy_measurement_without_scope_cannot_be_compared(report_store):
    record=execute(report_store,SESSIONS[0],demo=True)
    old=save_measurement(report_store,record['execution_id'],{'manual_seconds':600,'ai_human_seconds':120},'legacy')
    result=comparison(record,old)
    assert not result['comparable'] and result['metrics']['human_seconds_saved'] is None


def test_held_failed_and_duplicate_runs_cannot_claim_new_task_savings(report_store):
    record=execute(report_store,SESSIONS[0],demo=True);observation=observed(report_store,record)
    for status in ('HELD','FAILED'):
        changed={**record,'status':status}
        assert not comparison(changed,observation)['comparable']
    reused=execute(report_store,SESSIONS[0],demo=True)
    assert not comparison(reused,observation)['comparable']


def test_zero_denominator_and_negative_savings_are_preserved(report_store):
    record=execute(report_store,SESSIONS[0],demo=True)
    observation=observed(report_store,record,manual_seconds=0,manual_cost_krw=0,
        manual_reviewed_items=0,manual_correct_items=0,ai_exception_cases=0,ai_handled_exceptions=0)
    result=comparison(record,observation);m=result['metrics']
    assert m['human_seconds_saved']==-120 and m['human_time_reduction_percent'] is None
    assert m['cost_saved_krw']==-400 and m['cost_reduction_percent'] is None
    assert m['manual_rate_percent'] is None and m['ai_exception_rate_percent'] is None
    assert projection(result,12,1600)['annual_hours_saved']==pytest.approx(-.4)


def test_projection_requires_assumptions_and_never_produces_headcount(report_store):
    record=execute(report_store,SESSIONS[0],demo=True)
    result=comparison(record,observed(report_store,record))
    assert projection(result)['manual_annual_hours'] is None
    estimate=projection(result,30,1600)
    assert estimate['manual_annual_hours']==5 and estimate['residual_annual_hours']==1
    assert estimate['annual_hours_saved']==4 and estimate['annual_cost_saved_krw']==18000
    assert estimate['workload_fte_difference']==.0025 and estimate['headcount_reduction'] is None
    assert projection(result,30)['manual_workload_fte'] is None


@pytest.mark.parametrize('annual,hours',[(0,1600),(-1,1600),(1.5,1600),(12,0),(12,float('inf')),(True,1600)])
def test_invalid_projection_assumptions_fail(annual,hours,report_store):
    record=execute(report_store,SESSIONS[0],demo=True)
    with pytest.raises(ValueError):projection(comparison(record),annual,hours)


def test_readiness_is_count_of_valid_fields_not_a_replacement_score():
    packet=demo_inputs();assert readiness(packet)['satisfied']==5
    packet['fields']['schedule'][0].update(value='2026-05-14',end='2026-05-15')
    result=readiness(packet)
    assert result['satisfied']==4 and not result['ready']
    assert '교육 시작·종료 시각' in result['missing']


def test_report_snapshots_are_persisted_and_scoped_to_execution(report_store):
    record=execute(report_store,SESSIONS[0],demo=True);observation=observed(report_store,record)
    original=deepcopy(report_store.load_run())
    saved=save_report(report_store,record['execution_id'],observation['measurement_id'],30,1600)
    assert saved['projection']['annual_hours_saved']==4
    assert saved['measurement_snapshot']['scope'] and saved['execution_snapshot']['input_snapshot']['demo']
    other=execute(report_store,SESSIONS[0],demo=True)
    with pytest.raises(ValueError):save_report(report_store,other['execution_id'],observation['measurement_id'],30,1600)
    reopened=Store(report_store.s,report_store.run_id)
    try:assert saved_reports(reopened)[0]==saved
    finally:reopened.db.close()
    assert report_store.load_run()==original


@pytest.mark.parametrize('values',[
    {},{'ai_cost_krw':float('nan')},{'manual_seconds':True},{'manual_reviewed_items':1},
    {'manual_exception_cases':1,'manual_handled_exceptions':2},
    {'reviewed_items':1.5,'correct_items':1},
])
def test_bad_measurements_are_rejected(report_store,values):
    record=execute(report_store,SESSIONS[0],demo=True)
    with pytest.raises(ValueError):save_measurement(report_store,record['execution_id'],values,'test')


def test_real_streamlit_entrypoint_can_measure_and_save_conditional_report(report_store,monkeypatch):
    from streamlit.testing.v1 import AppTest
    import frontend.simple_app as ui
    monkeypatch.setattr(ui,'Settings',lambda:report_store.s)
    monkeypatch.setattr(ui,'read_job',lambda settings:{})
    state=report_store.load_run()
    state['tasks']=[{'task_id':TASK_ID,'task_name':{'value':'사내 AI 정기 교육 및 실습 운영','status':'FACT'},'department_name':'교육·지식관리부'}]
    report_store.save_run(state)
    record=execute(report_store,SESSIONS[0],demo=True)
    app=AppTest.from_file('frontend/app.py',default_timeout=30).run()
    app.button(key='open_education_lab').click().run()
    assert not app.exception
    assert any(t.label=='진행 단계·업무 재설계' for t in app.tabs)
    app.text_input(key='measure_manual_seconds_'+record['execution_id']).set_value('600')
    app.text_input(key='measure_ai_human_seconds_'+record['execution_id']).set_value('120')
    app.text_input(key='measure_scope_'+record['execution_id']).set_value('합성 입력 1회, 동일 공지 검수 기준')
    app.text_input(key='measure_note_'+record['execution_id']).set_value('UI 테스트용 수치. 회사 실측 아님')
    app.checkbox(key='measure_same_scope_'+record['execution_id']).check()
    next(b for b in app.button if b.label=='실측 기록 저장').click().run()
    assert not app.exception
    assert measurements(report_store,history(report_store)[0][0]['execution_id'])
    app.number_input(key='effect_annual_runs').set_value(30)
    app.number_input(key='effect_annual_hours').set_value(1600.0).run()
    app.button(key='effect_save_report').click().run()
    assert not app.exception
    result=saved_reports(report_store)[0]
    assert result['demo'] and result['projection']['annual_hours_saved']==4
    assert result['projection']['headcount_reduction'] is None

    second=execute(report_store,SESSIONS[0],demo=True)
    app.run()
    app.selectbox(key='edu_record').set_value(second).run()
    assert not app.exception
    assert app.text_input(key='measure_manual_seconds_'+second['execution_id']).value==''
    assert not app.checkbox(key='measure_same_scope_'+second['execution_id']).value
