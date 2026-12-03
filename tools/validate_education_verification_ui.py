"""Validate fault-injection UI using copied real sources in a separate test DB."""
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
import urllib.request
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from playwright.sync_api import sync_playwright
from config import Settings
from knowledge_engine.storage import Store,atomic_json
from knowledge_engine.education_agent import TASK_ID,SESSIONS,extract_inputs
from tools.validate_education_ui import originals


def main():
    root=Path(__file__).resolve().parents[1]
    real=Store(Settings(),'20261127T023017_c616a71e');before=originals(real)
    tables=['education_board','education_executions','education_measurements','education_reports','events']
    counts=lambda:{t:real.db.execute('SELECT count(*) FROM '+t).fetchone()[0] for t in tables}
    before_counts=counts()
    docs=real.documents();packets=extract_inputs(docs)
    ids={e['source_id'] for p in packets.values() for values in p['fields'].values() for fact in values for e in fact['evidence']}
    directory=root/'outputs'/'education_verification_browser_fixture'/time.strftime('%Y%m%dT%H%M%S')
    directory.mkdir(parents=True,exist_ok=True)
    settings=Settings(overrides={'SQLITE_PATH':str(directory/'test.db'),'DATA_DIR':str(directory/'data')})
    fixture=Store(settings,'verification_browser_fixture')
    for doc in docs:
        if doc.source_id in ids:fixture.put(doc)
    task=next(t for t in real.load_run()['tasks'] if t['task_id']==TASK_ID)
    fixture.save_run({'root_url':'https://example.com/isolated-verification','tasks':[task]})
    fixture.db.close()
    with socket.socket() as sock:sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
    environment={**os.environ,'SQLITE_PATH':str(directory/'test.db'),'DATA_DIR':str(directory/'data'),
        'OUTPUT_DIR':str(directory/'outputs'),'ALLOW_EXTERNAL_LLM_PROCESSING':'false'}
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
        else:raise RuntimeError('Fixture app did not start')
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='msedge',headless=True)
            page=browser.new_page(viewport={'width':1440,'height':1080},accept_downloads=True)
            page.on('pageerror',lambda e:errors.append(str(e)))
            page.goto(f'http://127.0.0.1:{port}')
            page.get_by_role('button',name='정의된 업무 보기',exact=True).wait_for(timeout=60000)
            page.locator('[data-testid="stSidebar"] [data-testid="stExpander"] summary').filter(has_text='개별 활동 실험').click()
            page.get_by_role('button',name='교육 공지 실험실 열기',exact=True).click()
            page.get_by_role('heading',name='교육 공지 실험실',exact=True).wait_for(timeout=60000)
            page.get_by_role('tab',name='예외 대응 검증',exact=True).click()
            page.get_by_role('button',name='격리된 예외 대응 검증 실행',exact=True).click()
            page.get_by_text('통과 12건 · 실패 0건 · 시험하지 않음 0건',exact=True).wait_for(timeout=30000)
            with page.expect_download() as download:
                page.get_by_role('button',name='예외 대응 검증 JSON 다운로드',exact=True).click()
            target=root/'outputs/education_verification_download.json';download.value.save_as(target)
            result=json.loads(target.read_text(encoding='utf-8'))
            assert result['counts']=={'PASS':12,'FAIL':0,'NOT_RUN':0}
            assert result['kind']=='isolated_fault_injection' and not result['company_observation']
            page.screenshot(path=str(root/'outputs/education_verification_preview.png'),full_page=True)
            page.reload()
            page.get_by_role('button',name='정의된 업무 보기',exact=True).wait_for(timeout=60000)
            page.locator('[data-testid="stSidebar"] [data-testid="stExpander"] summary').filter(has_text='개별 활동 실험').click()
            page.get_by_role('button',name='교육 공지 실험실 열기',exact=True).click()
            page.get_by_role('heading',name='교육 공지 실험실',exact=True).wait_for(timeout=60000)
            page.get_by_role('tab',name='예외 대응 검증',exact=True).wait_for(timeout=30000)
            page.get_by_role('tab',name='예외 대응 검증',exact=True).click()
            page.get_by_text('통과 12건 · 실패 0건 · 시험하지 않음 0건',exact=True).wait_for(timeout=30000)
            panel=page.get_by_role('tabpanel',name='예외 대응 검증',exact=True)
            panel.get_by_text('팀 시연시간 10:00~18:00 적용',exact=True).click()
            assert not panel.get_by_role('checkbox',name='팀 시연시간 10:00~18:00 적용',exact=True).is_checked()
            page.get_by_role('button',name='격리된 예외 대응 검증 실행',exact=True).click()
            page.get_by_text('통과 0건 · 실패 0건 · 시험하지 않음 12건',exact=True).wait_for(timeout=30000)
            assert not errors and not page.locator('[data-testid="stException"]').count()
            browser.close()
        check=Store(settings,'verification_browser_fixture')
        assert check.db.execute('SELECT count(*) FROM education_verifications').fetchone()[0]==2
        for t in ['education_board','education_executions','education_measurements','education_reports','events']:
            assert check.db.execute('SELECT count(*) FROM '+t).fetchone()[0]==0
        check.db.close()
        assert originals(real)==before and counts()==before_counts
        summary={'copied_real_sources':True,'injected_faults_are_synthetic':True,'passed_cases':12,
            'official_time_missing_cases_not_run':12,'download_and_reload':True,'real_data_preserved':True,
            'test_posts_and_executions_in_real_history':0,'paid_api_calls':0,'page_errors':errors}
        atomic_json(root/'outputs/education_verification_validation.json',summary)
        print(json.dumps(summary,ensure_ascii=False))
    finally:
        process.terminate()
        try:process.wait(timeout=10)
        except subprocess.TimeoutExpired:process.kill();process.wait(timeout=5)
        log.close();real.db.close()


if __name__=='__main__':main()
