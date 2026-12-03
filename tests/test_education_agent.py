from copy import deepcopy
from datetime import date as Date, timedelta
import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
import pytest
from config import Settings
from knowledge_engine.schemas import SourceDocument, Segment
from knowledge_engine.storage import Store
from knowledge_engine.education_agent import (
    TASK_ID, SESSIONS, REPO, extract_inputs, demo_inputs, validate, execute,
    history, save_measurement, measurements,
)


def document(sid,title,segments,platform='notion',url='https://example.com/source'):
    return SourceDocument(source_id=sid,title=title,url=url,platform=platform,
        access_status='FETCHED',metadata={'public':True},
        segments=[Segment(location=k,text=v) for k,v in segments])


def source_documents(timed=False):
    docs=[]
    for n,date,title in [(11,'2026-05-14','MCP 기초'),(12,'2026-05-21','Docker로 실습 환경 배포')]:
        docs.append(document('session'+str(n),title,[('header',
            f'과정\n사내 AI 정기 교육 2026 상반기 · {n}회차\n일시\n{date} · 시간은 캘린더 참고\n준비물\n노트북, Node.js\n실습 저장소\n공용 저장소')]))
    docs.append(document('repo','repo',[
        ('README.md@sha','EDU-2026-H1-11\nEDU-2026-H1-12\n| `mcp_server/server.py` | 11 | MCP |\n| `Dockerfile` | 12 | Docker |'),
        ('CONTRIBUTING.md@sha','Fork → Clone → 브랜치 → 커밋·Push → 원본 Pull Request')],platform='github',url=REPO))
    for n,date,title in [(11,'2026-05-14','MCP 기초'),(12,'2026-05-21','Docker로 실습 환경 배포')]:
        event={'summary':title,'start':date+('T14:00:00+09:00' if timed else ''),
               'end':date+'T15:30:00+09:00' if timed else (Date.fromisoformat(date)+timedelta(days=1)).isoformat(),'status':'CONFIRMED'}
        docs.append(document('calendar'+str(n),'calendar',[('event:'+str(n),json.dumps(event,ensure_ascii=False))],'google_calendar'))
    return docs


@pytest.fixture
def saved_store(tmp_path):
    settings=Settings(overrides={'SQLITE_PATH':str(tmp_path/'knowledge.db'),
        'DATA_DIR':str(tmp_path/'data'),'OUTPUT_DIR':str(tmp_path/'outputs')})
    store=Store(settings,'test_run')
    for doc in source_documents():store.put(doc)
    store.save_run({'root_url':'https://example.com','tasks':[]})
    yield store
    store.db.close()


def test_real_all_day_is_held_without_post_or_run_changes(saved_store):
    before=saved_store.load_run()
    record=execute(saved_store,SESSIONS[0])
    assert record['status']=='HELD' and any('시각' in r for r in record['reasons'])
    assert history(saved_store)[1]==[]
    assert saved_store.load_run()==before
    assert record['api']['calls']==0 and record['comparison']['manual_seconds'] is None


def test_explicit_fields_and_repository_paths_remain_session_scoped():
    packets=extract_inputs(source_documents())
    assert [x['value'] for x in packets[SESSIONS[0]]['fields']['practice']]==['mcp_server/server.py']
    assert [x['value'] for x in packets[SESSIONS[1]]['fields']['practice']]==['Dockerfile']
    assert packets[SESSIONS[0]]['fields']['date'][0]['value']=='2026-05-14'


def test_twelve_material_in_eleven_is_held_even_if_scope_is_forged(saved_store):
    packets=extract_inputs(source_documents(True));trusted=packets[SESSIONS[0]]
    changed=deepcopy(trusted)
    changed['fields']['practice']=packets[SESSIONS[1]]['fields']['practice']
    assert any('다른 회차' in r for r in validate(changed,trusted))
    changed['fields']['practice'][0]['session_ids']=[SESSIONS[0]]
    assert any('검증된 근거 없음' in r for r in validate(changed,trusted))
    record=execute(saved_store,SESSIONS[0],packet=changed)
    assert record['status']=='HELD' and not history(saved_store)[1]


@pytest.mark.parametrize('key',['date','schedule','preparation','practice','submission'])
def test_missing_required_data_is_held(key):
    trusted=demo_inputs();packet=deepcopy(trusted);packet['fields'][key]=[]
    assert any('누락' in r for r in validate(packet,trusted))


@pytest.mark.parametrize('start,end',[
    ('2026-05-15T14:00:00+09:00','2026-05-15T15:00:00+09:00'),
    ('2026-05-14T14:00:00','2026-05-14T15:00:00'),
    ('2026-05-14T16:00:00+09:00','2026-05-14T15:00:00+09:00')])
def test_invalid_or_conflicting_schedule_is_held(start,end):
    trusted=demo_inputs();trusted['fields']['schedule'][0].update(value=start,end=end)
    assert validate(trusted,trusted)


def test_conflicting_calendar_times_are_held():
    trusted=demo_inputs();other=deepcopy(trusted['fields']['schedule'][0])
    other['value']='2026-05-14T13:00:00+09:00';trusted['fields']['schedule'].append(other)
    assert '캘린더 일정 충돌' in validate(trusted,trusted)


def test_matching_sources_can_publish_without_model(saved_store):
    for doc in source_documents(True):saved_store.put(doc)
    result=execute(saved_store,SESSIONS[0])
    assert result['status']=='READY' and result['post_id']
    post=history(saved_store)[1][0]
    assert 'mcp_server/server.py' in post['body'] and '2026-05-14T14:00:00+09:00' in post['body']
    assert REPO in post['body'] and not post['demo']


def test_demo_is_labelled_and_idempotent_with_persistent_history(saved_store):
    first=execute(saved_store,SESSIONS[0],demo=True)
    second=execute(saved_store,SESSIONS[0],demo=True)
    assert first['post_id']==second['post_id'] and second['reused_post']
    assert len(history(saved_store)[0])==2 and len(history(saved_store)[1])==1
    assert '시연용 합성' in history(saved_store)[1][0]['body']
    assert len(history(saved_store)[1][0]['input_snapshot']['fields'])==5


def test_concurrent_reexecution_produces_one_post(saved_store):
    def run(_):
        store=Store(saved_store.s,saved_store.run_id)
        try:return execute(store,SESSIONS[0],demo=True)['post_id']
        finally:store.db.close()
    with ThreadPoolExecutor(max_workers=2) as executor:ids=list(executor.map(run,range(2)))
    assert len(set(ids))==1 and len(history(saved_store)[1])==1


def test_post_failure_rolls_back_and_never_returns_ready(saved_store):
    history(saved_store)
    saved_store.db.execute("CREATE TRIGGER fail_board BEFORE INSERT ON education_board BEGIN SELECT RAISE(ABORT, 'test'); END")
    record=execute(saved_store,SESSIONS[0],demo=True)
    assert record['status']=='FAILED' and record['post_id'] is None
    assert not history(saved_store)[1]
    assert not any(r['status']=='READY' for r in history(saved_store)[0])


def test_changed_input_does_not_silently_reuse_stale_post(saved_store):
    for doc in source_documents(True):saved_store.put(doc)
    first=execute(saved_store,SESSIONS[0])
    doc=source_documents(True)[0];doc.segments[0].text=doc.segments[0].text.replace('노트북','노트북 2대')
    saved_store.put(doc)
    result=execute(saved_store,SESSIONS[0])
    assert result['status']=='HELD' and result['post_id'] is None
    assert history(saved_store)[1][0]['post_id']==first['post_id']


def test_measurements_preserve_unmeasured_fields_and_history(saved_store):
    record=execute(saved_store,SESSIONS[0],demo=True)
    save_measurement(saved_store,record['execution_id'],{'manual_seconds':60},'스톱워치 1회 관측')
    assert measurements(saved_store,record['execution_id'])[0]['values']=={'manual_seconds':60}
    assert history(saved_store)[0][0]['comparison']['accuracy']=='미측정'
    for values in ({'manual_seconds':-1},{'manual_seconds':float('nan')},{'reviewed_items':2,'correct_items':3}):
        with pytest.raises(ValueError):save_measurement(saved_store,record['execution_id'],values,'메모')


def test_existing_streamlit_entrypoint_reaches_trial_and_board(saved_store,monkeypatch):
    from streamlit.testing.v1 import AppTest
    import frontend.simple_app as ui
    monkeypatch.setattr(ui,'Settings',lambda:saved_store.s)
    monkeypatch.setattr(ui,'read_job',lambda settings:{})
    task={'task_id':TASK_ID,'task_name':{'value':'사내 AI 정기 교육 및 실습 운영','status':'FACT'},
          'department_name':'교육·지식관리부'}
    state=saved_store.load_run();state['tasks']=[task];saved_store.save_run(state)
    app=AppTest.from_file('frontend/app.py',default_timeout=30).run()
    assert not app.exception
    assert not app.tabs
    app.button(key='open_education_lab').click().run()
    assert not app.exception
    assert any(t.label=='AI 대체 평가' for t in app.tabs)
    app.radio(key='edu_mode').set_value('실제 저장 자료').run()
    app.button(key='edu_execute').click().run()
    assert not app.exception and any('보류' in x.value for x in app.warning)
    app.radio(key='edu_mode').set_value('시연용 합성 데이터').run()
    app.button(key='edu_execute').click().run()
    assert not app.exception and any('준비 완료' in x.value for x in app.success)
    assert any('시연용 합성 데이터' in x.value for x in app.text)
    app.button(key='edu_execute').click().run()
    assert not app.exception and len(history(saved_store)[1])==1
