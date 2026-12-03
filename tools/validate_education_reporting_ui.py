"""Exercise phases 6/7 in a disposable, clearly synthetic app database."""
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
from knowledge_engine.education_agent import TASK_ID,SESSIONS,execute
from knowledge_engine.education_reporting import saved_reports
from tools.validate_education_ui import originals


def main():
    root=Path(__file__).resolve().parents[1]
    origin=Store(Settings(),'20261127T023017_c616a71e');before=originals(origin)
    task=next(t for t in origin.load_run()['tasks'] if t['task_id']==TASK_ID)
    fixture=root/'outputs'/'education_workflow_browser_fixture'/time.strftime('%Y%m%dT%H%M%S')
    fixture.mkdir(parents=True,exist_ok=True)
    settings=Settings(overrides={'SQLITE_PATH':str(fixture/'test.db'),'DATA_DIR':str(fixture/'data')})
    store=Store(settings,'demo_workflow')
    store.save_run({'root_url':'https://example.com/synthetic-workflow','tasks':[task]})
    execute(store,SESSIONS[0],demo=True,trigger='browser_fixture_setup')
    with socket.socket() as sock:sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
    environment={**os.environ,'SQLITE_PATH':str(fixture/'test.db'),'DATA_DIR':str(fixture/'data')}
    output=(fixture/'streamlit.log').open('w',encoding='utf-8')
    process=subprocess.Popen([sys.executable,'-m','streamlit','run','frontend/app.py',
        '--server.address','127.0.0.1','--server.port',str(port),'--server.headless','true',
        '--browser.gatherUsageStats','false'],cwd=root,env=environment,stdout=output,stderr=output,
        creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    errors=[]
    try:
        for attempt in range(60):
            try:
                with urllib.request.urlopen(f'http://127.0.0.1:{port}/_stcore/health',timeout=1) as response:
                    if response.status==200:break
            except OSError:time.sleep(.3)
        else:raise RuntimeError('Fixture Streamlit failed to start')
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='msedge',headless=True)
            page=browser.new_page(viewport={'width':1440,'height':1080})
            page.on('pageerror',lambda e:errors.append(str(e)))
            page.goto(f'http://127.0.0.1:{port}',wait_until='domcontentloaded')
            page.get_by_role('button',name='정의된 업무 보기',exact=True).wait_for(timeout=60000)
            page.locator('[data-testid="stSidebar"] [data-testid="stExpander"] summary').filter(has_text='개별 활동 실험').click()
            page.get_by_role('button',name='교육 공지 실험실 열기',exact=True).click()
            page.get_by_role('heading',name='교육 공지 실험실',exact=True).wait_for(timeout=60000)
            page.get_by_role('tab',name='실행 기록·비교',exact=True).click()
            for label,value in [
                ('기존 방식의 사람 활동 시간(초)','600'),
                ('AI 방식의 사람 활동 시간(검토·수정 포함, 초)','120'),
                ('기존 방식 총비용(인건비·운영비 포함, 원)','1000'),
                ('AI 방식 총비용(인건비·API·운영비 포함, 원)','400'),
                ('기존 방식 검토 항목 수','10'),('기존 방식 정확한 항목 수','8'),
                ('AI 방식 검토 항목 수','10'),('AI 방식 정확한 항목 수','9'),
                ('기존 방식 예외 전체 건수','4'),('기존 방식 예외 처리 성공 건수','2'),
                ('AI 방식 예외 전체 건수','4'),('AI 방식 예외 처리 성공 건수','3'),
                ('비교 범위·입력 자료·검수 기준','합성 입력 1회·동일 공지·검수 10항목'),
                ('측정 방법·사람 개입 내용·측정자 메모','브라우저 계산 검증용 합성 수치. 회사의 실측값이 아님')]:
                page.get_by_role('textbox',name=label,exact=True).fill(value)
            page.get_by_text('기존 방식과 AI 방식을 동일 입력·산출물·검수 기준으로 측정했습니다',exact=True).click()
            page.get_by_role('button',name='실측 기록 저장',exact=True).click()
            page.get_by_role('cell',name='480초 절감',exact=True).first.wait_for(timeout=30000)
            page.get_by_role('tab',name='실행 기록·비교',exact=True).scroll_into_view_if_needed()
            page.screenshot(path=str(root/'outputs/education_measured_comparison.png'))
            page.get_by_role('tab',name='조직·비용 효과',exact=True).click()
            runs=page.get_by_role('spinbutton',name='연간 업무 횟수 가정(회/년)',exact=True)
            runs.fill('30');runs.press('Enter')
            hours=page.get_by_role('spinbutton',name='1인 연간 가용 근무시간 가정(시간/년)',exact=True)
            hours.fill('1600');hours.press('Enter')
            page.get_by_role('button',name='비교·재설계 보고서 저장',exact=True).click()
            page.get_by_text('비교·재설계 보고서 저장 완료',exact=True).wait_for(timeout=30000)
            page.get_by_role('tab',name='조직·비용 효과',exact=True).scroll_into_view_if_needed()
            page.screenshot(path=str(root/'outputs/education_workload_projection.png'))
            assert not errors and not page.locator('[data-testid="stException"]').count()
            page.reload(wait_until='domcontentloaded')
            page.get_by_role('button',name='정의된 업무 보기',exact=True).wait_for(timeout=60000)
            page.locator('[data-testid="stSidebar"] [data-testid="stExpander"] summary').filter(has_text='개별 활동 실험').click()
            page.get_by_role('button',name='교육 공지 실험실 열기',exact=True).click()
            page.get_by_role('heading',name='교육 공지 실험실',exact=True).wait_for(timeout=60000)
            page.get_by_role('tab',name='조직·비용 효과',exact=True).click()
            page.get_by_role('button',name='비교·재설계 보고서 다운로드',exact=True).wait_for()
            browser.close()
        report=saved_reports(store)[0]
        assert report['demo'] and report['projection']['annual_hours_saved']==4
        assert report['projection']['annual_cost_saved_krw']==18000
        assert report['projection']['workload_fte_difference']==.0025
        assert report['projection']['headcount_reduction'] is None
        assert before==originals(origin)
        summary={'synthetic_fixture':True,'originals_preserved':True,'comparison':report['comparison'],
            'projection':report['projection'],'report_persisted_after_reload':True,'page_errors':errors,
            'paid_calls':0,'fixture_database':str(fixture/'test.db')}
        atomic_json(root/'outputs/education_workflow_validation.json',summary)
        print(json.dumps({'synthetic_fixture':True,'originals_preserved':True,'saved_after_reload':True,
            'human_seconds_saved':480,'annual_hours_saved':4,'annual_cost_saved_krw':18000,
            'workload_fte_difference':.0025,'headcount_reduction':None,'page_errors':errors},ensure_ascii=False))
    finally:
        process.terminate()
        try:process.wait(timeout=10)
        except subprocess.TimeoutExpired:process.kill();process.wait(timeout=5)
        output.close();store.db.close();origin.db.close()


if __name__=='__main__':main()
