from datetime import datetime,timedelta,timezone
import sqlite3
import pytest
from config import Settings
from knowledge_engine.storage import Store
from knowledge_engine.education_agent import execute,SESSIONS,TASK_ID,measurements
from knowledge_engine.education_pilot import create_pilot,update_pilot,list_pilots,RUBRIC
from knowledge_engine.education_reporting import comparison,save_report
from test_education_agent import source_documents


@pytest.fixture
def pilot_context(tmp_path,monkeypatch):
    from knowledge_engine import education_pilot
    store=Store(Settings(overrides={'SQLITE_PATH':str(tmp_path/'db'),'DATA_DIR':str(tmp_path/'data')}),'pilot_run')
    for doc in source_documents(True):store.put(doc)
    store.save_run({'root_url':'https://example.com','tasks':[]})
    record=execute(store,SESSIONS[0]);clock=[0]
    monkeypatch.setattr(education_pilot,'now',lambda:(datetime(2026,11,30,tzinfo=timezone.utc)+timedelta(seconds=clock[0])).isoformat())
    yield store,record,clock
    store.db.close()


def advance(store,value,action,**kwargs):
    return update_pilot(store,value['pilot_id'],value['version'],action,**kwargs)


def ready_for_checks(context):
    store,record,clock=context
    value=create_pilot(store,record['execution_id'],'자동화 검증용 수행자')
    value=advance(store,value,'manual_start')
    clock[0]=10;value=advance(store,value,'pause',body='수동 작성 중')
    clock[0]=110;value=advance(store,value,'resume')
    clock[0]=120;value=advance(store,value,'manual_finish',body='수동 공지 최종')
    clock[0]=130;value=advance(store,value,'review_start')
    clock[0]=137;value=advance(store,value,'review_finish',body='자동화 검토 후 최종')
    return value


def checks():return {side:{key:True for key,_ in RUBRIC} for side in ('manual','ai')}


def test_intervals_exclude_pause_and_link_outputs_to_existing_comparison(pilot_context):
    store,record,_=pilot_context;before=store.load_run();value=ready_for_checks(pilot_context)
    assert value['timers']['manual']['seconds']==20
    assert value['timers']['review']['seconds']==7
    result=advance(store,value,'finalize',checks=checks(),confirmed=True,note='테스트용 입력·독립 검증 아님')
    observation=measurements(store,record['execution_id'])[0]
    assert result['stage']=='COMPLETED' and observation['kind']=='paired_pilot'
    assert observation['values']['manual_seconds']==20 and observation['values']['ai_human_seconds']==7
    assert observation['values']['manual_correct_items']==8
    assert observation['pilot_snapshot']['manual_body']=='수동 공지 최종'
    assert observation['pilot_snapshot']['automated_body']!=observation['pilot_snapshot']['reviewed_body']
    assert not observation['actor_verified'] and observation['timing_confirmed_by_user']
    compared=comparison(record,observation)
    assert compared['metrics']['human_seconds_saved']==13 and compared['metrics']['cost_saved_krw'] is None
    assert compared['metrics']['ai_exception_rate_percent'] is None
    saved=save_report(store,record['execution_id'],observation['measurement_id'],30,1600)
    assert saved['measurement_snapshot']['pilot_id']==value['pilot_id']
    assert store.load_run()==before
    assert advance(store,result,'finalize',checks=checks(),confirmed=True,note='again')['measurement_id']==result['measurement_id']
    assert len(measurements(store,record['execution_id']))==1


def test_drafts_and_paused_timer_survive_restart(pilot_context):
    store,record,clock=pilot_context;value=create_pilot(store,record['execution_id'],'수행자')
    value=advance(store,value,'manual_start');clock[0]=5
    value=advance(store,value,'save_draft',body='임시 공지')
    clock[0]=9;value=advance(store,value,'pause',body='중단 시점 내용')
    reopened=Store(store.s,store.run_id)
    try:
        loaded=list_pilots(reopened)[0]
        assert loaded==value and loaded['manual_body']=='중단 시점 내용'
        assert loaded['timers']['manual']['seconds']==9 and loaded['timers']['manual']['running_since'] is None
    finally:reopened.db.close()


def test_stale_request_invalid_transition_and_reversed_clock_do_not_mutate(pilot_context):
    store,record,clock=pilot_context;value=create_pilot(store,record['execution_id'],'수행자')
    with pytest.raises(ValueError):advance(store,value,'review_start')
    value=advance(store,value,'manual_start')
    with pytest.raises(ValueError):update_pilot(store,value['pilot_id'],0,'pause')
    clock[0]=-1
    with pytest.raises(ValueError):advance(store,value,'pause')
    assert list_pilots(store)[0]==value
    with pytest.raises(ValueError):advance(store,value,'manual_finish',body='')


@pytest.mark.parametrize('invalid',[
    {'confirmed':False}, {'checks':{'manual':{}}}, {'checks':None},
    {'costs':{'manual_cost_krw':-1}}, {'costs':{'ai_cost_krw':float('nan')}},
    {'costs':{'manual_seconds':100}}, {'note':''},
])
def test_unconfirmed_unknown_or_invalid_results_cannot_save(pilot_context,invalid):
    store,record,_=pilot_context;value=ready_for_checks(pilot_context)
    arguments={'checks':checks(),'confirmed':True,'note':'검수 메모',**invalid}
    with pytest.raises(ValueError):advance(store,value,'finalize',**arguments)
    assert list_pilots(store)[0]['stage']=='CHECKING' and not measurements(store,record['execution_id'])


def test_measurement_failure_rolls_back_pilot_completion(pilot_context):
    store,record,_=pilot_context;value=ready_for_checks(pilot_context)
    store.db.execute("CREATE TRIGGER fail_measure BEFORE INSERT ON education_measurements BEGIN SELECT RAISE(ABORT, 'test'); END")
    with pytest.raises(sqlite3.IntegrityError):advance(store,value,'finalize',checks=checks(),confirmed=True,note='메모')
    assert list_pilots(store)[0]==value and not measurements(store,record['execution_id'])


def test_scope_rejects_reuse_synthetic_missing_and_foreign_runs(pilot_context):
    store,record,_=pilot_context
    for identity in ('missing',execute(store,SESSIONS[0])['execution_id'],execute(store,SESSIONS[0],demo=True)['execution_id']):
        with pytest.raises(ValueError):create_pilot(store,identity,'수행자')
    value=create_pilot(store,record['execution_id'],'수행자')
    other=Store(store.s,'foreign')
    try:
        assert list_pilots(other)==[]
        with pytest.raises(ValueError):update_pilot(other,value['pilot_id'],0,'manual_start')
    finally:other.db.close()


def test_original_streamlit_entrypoint_can_complete_paired_observation(pilot_context,monkeypatch):
    from streamlit.testing.v1 import AppTest
    import frontend.simple_app as ui
    store,record,_=pilot_context
    monkeypatch.setattr(ui,'Settings',lambda:store.s);monkeypatch.setattr(ui,'read_job',lambda settings:{})
    state=store.load_run();state['tasks']=[{'task_id':TASK_ID,
        'task_name':{'value':'사내 AI 정기 교육 및 실습 운영','status':'FACT'},'department_name':'교육·지식관리부'}]
    store.save_run(state)
    app=AppTest.from_file('frontend/app.py',default_timeout=30).run()
    app.button(key='open_education_lab').click().run()
    assert not app.exception and any(t.label=='실제 비교 실험' for t in app.tabs)
    app.text_input(key='pilot_participant').set_value('UI 자동화 검증 수행자')
    app.button(key='pilot_create').click().run();assert not app.exception
    identity=list_pilots(store)[0]['pilot_id'];prefix='pilot_'+identity
    app.button(key=prefix+'_manual_start').click().run()
    app.text_area(key=prefix+'_manual_body').set_value('테스트 수동 공지')
    app.button(key=prefix+'_pause_resume').click().run()
    assert list_pilots(store)[0]['manual_body']=='테스트 수동 공지'
    app.button(key=prefix+'_pause_resume').click().run()
    app.button(key=prefix+'_finish').click().run()
    app.button(key=prefix+'_review_start').click().run()
    app.text_area(key=prefix+'_review_body').set_value('테스트 자동화 검토 공지')
    app.button(key=prefix+'_finish').click().run()
    assert not app.exception and list_pilots(store)[0]['stage']=='CHECKING'
    for side in ('manual','ai'):
        for key,_ in RUBRIC:app.selectbox(key=prefix+'_'+side+'_'+key).set_value('충족')
    app.text_input(key=prefix+'_note').set_value('UI 자동화 검증이며 실제 사람 관측 아님')
    app.checkbox(key=prefix+'_confirmed').check()
    next(button for button in app.button if button.label=='실험 결과를 실측 비교에 저장').click().run()
    assert not app.exception and list_pilots(store)[0]['stage']=='COMPLETED'
    assert len(measurements(store,record['execution_id']))==1
