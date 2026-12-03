"""Verify the readable report and deduplicated ledger using an isolated synthetic fixture."""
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
from knowledge_engine.education_agent import TASK_ID,SESSIONS,execute,save_measurement
from knowledge_engine.education_reporting import save_report
from knowledge_engine.education_outcomes import task_cost_summary
from tools.validate_education_ui import originals


def main():
    root=Path(__file__).resolve().parents[1]
    original=Store(Settings(),'20261127T023017_c616a71e');before=originals(original)
    real_reports=original.db.execute('SELECT count(*) FROM education_reports').fetchone()[0]
    task=next(t for t in original.load_run()['tasks'] if t['task_id']==TASK_ID)
    directory=root/'outputs'/'education_outcomes_browser_fixture'/time.strftime('%Y%m%dT%H%M%S');directory.mkdir(parents=True,exist_ok=True)
    settings=Settings(overrides={'SQLITE_PATH':str(directory/'test.db'),'DATA_DIR':str(directory/'data')})
    store=Store(settings,'outcomes_browser_fixture');store.save_run({'root_url':'https://example.com/outcomes-fixture','tasks':[task]})
    record=execute(store,SESSIONS[0],demo=True);reused=execute(store,SESSIONS[0],demo=True)
    for value in (record,reused):
        value.update(draft_id='fixture-draft',generation_api={'calls':1,'cost_usd':.02,'reserved_cost_usd':.05})
        with store.db:store.db.execute('UPDATE education_executions SET value=? WHERE execution_id=?',
                                      (json.dumps(value,ensure_ascii=False),value['execution_id']))
    store.event('api_attempt',{'purpose':'education_notice_draft','attempt_id':'fixture-request','education_draft_id':'fixture-draft','reserved_cost_usd':.05,'synthetic_fixture':True})
    store.event('api_usage',{'purpose':'education_notice_draft','attempt_id':'fixture-request','education_draft_id':'fixture-draft','estimated_cost_usd':.02,'synthetic_fixture':True})
    observed=save_measurement(store,record['execution_id'],{'manual_seconds':600,'ai_human_seconds':120,
        'manual_cost_krw':1000,'ai_cost_krw':400,'manual_reviewed_items':10,'manual_correct_items':8,
        'reviewed_items':10,'correct_items':7,'manual_exception_cases':4,'manual_handled_exceptions':2,
        'ai_exception_cases':4,'ai_handled_exceptions':2},
        '오프라인 합성 검증 <script>window.unwanted=true</script>',scope='같은 조건의 합성 관측',same_scope_confirmed=True)
    observed['kind']='synthetic_example'
    with store.db:store.db.execute('UPDATE education_measurements SET value=? WHERE measurement_id=?',
                                  (json.dumps(observed,ensure_ascii=False),observed['measurement_id']))
    report=save_report(store,record['execution_id'],observed['measurement_id'],30,1600)
    assert report['task_api_cost_snapshot']['requests']==1 and report['task_api_cost_snapshot']['total_cost_usd']==.02
    with socket.socket() as sock:sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
    environment={**os.environ,'SQLITE_PATH':str(directory/'test.db'),'DATA_DIR':str(directory/'data'),'OUTPUT_DIR':str(directory/'outputs'),
                 'ALLOW_EXTERNAL_LLM_PROCESSING':'false'}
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
            page.get_by_role('tab',name='실행 기록·비교',exact=True).click()
            page.locator('[data-testid="stExpander"] summary').filter(has_text='교육 자동화 API 비용 원장').click()
            page.get_by_role('cell',name='0.02 USD',exact=True).first.wait_for(timeout=30000)
            page.get_by_role('tab',name='조직·비용 효과',exact=True).click()
            page.get_by_role('button',name='읽기 쉬운 HTML 보고서 다운로드',exact=True).wait_for(timeout=30000)
            with page.expect_download() as event:
                page.get_by_role('button',name='읽기 쉬운 HTML 보고서 다운로드',exact=True).click()
            target=root/'outputs/education_outcome_report_fixture.html';event.value.save_as(target)
            html=target.read_text(encoding='utf-8')
            assert '<script>' not in html and '&lt;script&gt;' in html
            assert '이번 관측에서 품질 저하' in html and '합성 예시 수치' in html
            assert '0.02 USD' in html and '원화 총비용' in html
            await_requests=[]
            preview=browser.new_page(viewport={'width':1100,'height':1200})
            preview.on('request',lambda request:await_requests.append(request.url) if request.url.startswith(('http://','https://')) else None)
            preview.goto(target.as_uri(),wait_until='load')
            preview.get_by_role('heading',name='업무 자동화 비교·잔존 업무 보고서',exact=True).wait_for()
            assert preview.evaluate('typeof window.unwanted')=='undefined' and not await_requests
            preview.screenshot(path=str(root/'outputs/education_outcome_report_preview.png'),full_page=True)
            assert not errors and not page.locator('[data-testid="stException"]').count()
            browser.close()
        assert originals(original)==before
        assert original.db.execute('SELECT count(*) FROM education_reports').fetchone()[0]==real_reports
        summary={'synthetic_fixture':True,'real_api_calls':0,'duplicate_draft_references_not_summed':True,
            'ledger_requests':task_cost_summary(store)['requests'],'generation_cost_usd':.02,
            'outcome':'QUALITY_REGRESSION','html_downloaded':True,'html_script_escaped':True,
            'html_external_requests':0,'originals_preserved':True,'real_reports_unchanged':True,'page_errors':errors}
        atomic_json(root/'outputs/education_outcomes_validation.json',summary);print(json.dumps(summary,ensure_ascii=False))
    finally:
        process.terminate()
        try:process.wait(timeout=10)
        except subprocess.TimeoutExpired:process.kill();process.wait(timeout=5)
        log.close();store.db.close();original.db.close()


if __name__=='__main__':main()
