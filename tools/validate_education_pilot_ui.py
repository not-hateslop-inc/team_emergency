"""Run the paired-observation UI against an isolated fixture, never real measurements."""
from copy import deepcopy
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import time
import urllib.request
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from playwright.sync_api import sync_playwright
from config import Settings
from knowledge_engine.storage import Store,atomic_json
from knowledge_engine.education_agent import TASK_ID,history,init_tables,measurements
from knowledge_engine.education_pilot import list_pilots,RUBRIC
from tools.validate_education_ui import originals


def main():
    root=Path(__file__).resolve().parents[1]
    original=Store(Settings(),'20261127T023017_c616a71e');before=originals(original)
    original_count=original.db.execute('SELECT count(*) FROM education_measurements').fetchone()[0]
    runs,posts=history(original)
    record=deepcopy(next(r for r in runs if r['status']=='READY' and not r.get('reused_post') and not r['demo']))
    post=deepcopy(next(p for p in posts if p['post_id']==record['post_id']))
    task=next(t for t in original.load_run()['tasks'] if t['task_id']==TASK_ID)
    directory=root/'outputs'/'education_pilot_browser_fixture'/time.strftime('%Y%m%dT%H%M%S');directory.mkdir(parents=True,exist_ok=True)
    settings=Settings(overrides={'SQLITE_PATH':str(directory/'test.db'),'DATA_DIR':str(directory/'data')})
    store=Store(settings,'pilot_browser_fixture');init_tables(store)
    record.update(execution_id='fixture_'+record['execution_id'],run_id=store.run_id,validation_fixture=True)
    post['post_id']='fixture_'+post['post_id'];record['post_id']=post['post_id']
    with store.db:
        store.db.execute('INSERT INTO education_executions VALUES (?,?,?,?,?,?)',
            (record['execution_id'],store.run_id,TASK_ID,record['session_id'],int(record['demo']),json.dumps(record,ensure_ascii=False)))
        store.db.execute('INSERT INTO education_board VALUES (?,?,?,?,?,?)',
            (store.run_id,TASK_ID,record['session_id'],int(record['demo']),post['post_id'],json.dumps(post,ensure_ascii=False)))
    store.save_run({'root_url':'https://example.com/pilot-ui-fixture','tasks':[task]})
    with socket.socket() as sock:sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
    environment={**os.environ,'SQLITE_PATH':str(directory/'test.db'),'DATA_DIR':str(directory/'data')}
    log=(directory/'streamlit.log').open('w',encoding='utf-8')
    process=subprocess.Popen([sys.executable,'-m','streamlit','run','frontend/app.py','--server.address','127.0.0.1',
        '--server.port',str(port),'--server.headless','true','--browser.gatherUsageStats','false'],cwd=root,
        env=environment,stdout=log,stderr=log,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    errors=[]
    try:
        for _ in range(60):
            try:
                with urllib.request.urlopen(f'http://127.0.0.1:{port}/_stcore/health',timeout=1) as response:
                    if response.status==200:break
            except OSError:time.sleep(.3)
        else:raise RuntimeError('Fixture Streamlit did not start')
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='msedge',headless=True)
            page=browser.new_page(viewport={'width':1440,'height':1080},accept_downloads=True)
            page.on('pageerror',lambda e:errors.append(str(e)))
            page.goto(f'http://127.0.0.1:{port}',wait_until='domcontentloaded')
            page.get_by_role('button',name='정의된 업무 보기',exact=True).wait_for(timeout=60000)
            page.locator('[data-testid="stSidebar"] [data-testid="stExpander"] summary').filter(has_text='개별 활동 실험').click()
            page.get_by_role('button',name='교육 공지 실험실 열기',exact=True).click()
            page.get_by_role('heading',name='교육 공지 실험실',exact=True).wait_for(timeout=60000)
            page.get_by_role('tab',name='실제 비교 실험',exact=True).click()
            page.locator('[data-testid="stExpander"] summary').filter(has_text='새 실제 비교 실험 만들기').click()
            page.get_by_role('textbox',name='수행자 구분 이름(닉네임 가능)',exact=True).fill('브라우저 자동화 검증 (실제 사람 관측 아님)')
            page.get_by_role('button',name='실제 비교 실험 만들기',exact=True).click()
            page.get_by_role('button',name='수동 작성 시작',exact=True).wait_for(timeout=30000)
            page.get_by_role('button',name='수동 작성 시작',exact=True).click()
            body=page.get_by_role('textbox',name='수동 공지 작성',exact=True)
            body.fill('브라우저 검증용 수동 공지. 실제 사람 수행 관측이 아닙니다.')
            page.get_by_role('button',name='측정 일시정지',exact=True).click()
            page.get_by_role('button',name='측정 재개',exact=True).wait_for(timeout=30000)
            pilot=list_pilots(store)[0]
            assert pilot['manual_body'].startswith('브라우저 검증용') and pilot['stage']=='MANUAL_PAUSED'
            page.reload(wait_until='domcontentloaded')
            page.get_by_role('button',name='정의된 업무 보기',exact=True).wait_for(timeout=60000)
            page.locator('[data-testid="stSidebar"] [data-testid="stExpander"] summary').filter(has_text='개별 활동 실험').click()
            page.get_by_role('button',name='교육 공지 실험실 열기',exact=True).click()
            page.get_by_role('heading',name='교육 공지 실험실',exact=True).wait_for(timeout=60000)
            page.get_by_role('tab',name='실제 비교 실험',exact=True).click()
            page.get_by_role('button',name='측정 재개',exact=True).click()
            page.get_by_role('button',name='수동 작성 완료',exact=True).click()
            page.get_by_role('button',name='자동화 검토 시작',exact=True).wait_for(timeout=30000)
            page.get_by_role('button',name='자동화 검토 시작',exact=True).click()
            page.get_by_role('textbox',name='자동화 공지 검토·수정',exact=True).fill('브라우저 검증용 자동화 검토 공지. 실제 사람 관측이 아닙니다.')
            page.get_by_role('button',name='자동화 검토 완료',exact=True).click()
            for side in ('수동 결과','자동화 검토 후 결과'):
                for key,label in RUBRIC:
                    page.get_by_role('combobox',name=re.compile(re.escape(side+' · '+label)+'$')).click()
                    page.get_by_role('option',name='충족',exact=True).click()
            page.get_by_role('textbox',name='측정 방법·중단 시간·검수·비용 근거 메모',exact=True).fill('UI 자동화 검증. 실제 사람 활동·정확도 검수값으로 사용하지 않음.')
            page.get_by_text('기록된 구간이 실제 작업 시간이며 양쪽을 같은 입력·산출물 범위로 측정했음을 확인합니다',exact=True).click()
            page.get_by_role('button',name='실험 결과를 실측 비교에 저장',exact=True).click()
            page.get_by_role('button',name='실제 비교 실험 기록 다운로드',exact=True).wait_for(timeout=30000)
            with page.expect_download() as event:
                page.get_by_role('button',name='실제 비교 실험 기록 다운로드',exact=True).click()
            exported=root/'outputs/education_pilot_fixture_download.json';event.value.save_as(exported)
            data=json.loads(exported.read_text(encoding='utf-8'))
            assert data['pilot']['stage']=='COMPLETED' and data['measurement']['kind']=='paired_pilot'
            assert data['measurement']['values']['manual_reviewed_items']==8
            assert data['comparison']['metrics']['cost_saved_krw'] is None
            page.get_by_role('tab',name='실제 비교 실험',exact=True).scroll_into_view_if_needed()
            page.screenshot(path=str(root/'outputs/education_pilot_flow.png'))
            assert not errors and not page.locator('[data-testid="stException"]').count()
            browser.close()
        assert len(measurements(store,record['execution_id']))==1
        assert before==originals(original)
        assert original.db.execute('SELECT count(*) FROM education_measurements').fetchone()[0]==original_count
        result={'isolated_automated_ui_fixture':True,'actual_human_measurement':False,'paused_draft_survives_reload':True,
            'manual_and_review_outputs_saved':True,'eight_checks_each':True,'measurement_saved_once':True,
            'real_measurements_unchanged':True,'originals_preserved':True,'page_errors':errors,'paid_calls':0}
        atomic_json(root/'outputs/education_pilot_validation.json',result);print(json.dumps(result,ensure_ascii=False))
    finally:
        process.terminate()
        try:process.wait(timeout=10)
        except subprocess.TimeoutExpired:process.kill();process.wait(timeout=5)
        log.close();store.db.close();original.db.close()


if __name__=='__main__':main()
