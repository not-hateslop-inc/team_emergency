"""Offline-provider browser check. Never call a real model or alter original sources."""
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
import urllib.request
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tests'))
from playwright.sync_api import sync_playwright
from config import Settings
from knowledge_engine.storage import Store,atomic_json
from knowledge_engine.education_agent import TASK_ID,history
from knowledge_engine.education_llm import list_drafts
from test_education_agent import source_documents
from tools.validate_education_ui import originals

BOOTSTRAP=r'''
import os,sys,json
sys.path.insert(0,os.environ['EDUCATION_TEST_PROJECT_ROOT'])
from api_registry import APIRegistry
from knowledge_engine.education_llm import NoticeDraft,DraftSection
class OfflineProvider:
    def __init__(self,settings,store,state):self.store,self.state=store,state
    def structured_generate(self,messages,schema,**kwargs):
        data=json.loads(messages[1]['content'])
        self.store.event('api_attempt',{'reserved_cost_usd':0,'offline_fixture':True})
        self.state['usage']={'calls':1,'estimated_cost_usd':0}
        self.store.save_run(self.state)
        self.store.event('api_usage',{'estimated_cost_usd':0,'input_tokens':1,'output_tokens':1,'offline_fixture':True})
        return NoticeDraft(session_id=data['session_id'],title='실습 준비 및 제출 안내',
            introduction='아래 준비물과 제출 절차를 확인해 주세요.',
            sections=[DraftSection(field=key,fact_ids=[identity for identity,fact in data['facts'].items() if fact['field']==key])
                      for key in ('date','schedule','preparation','practice','submission')],
            closing='확인이 필요한 사항은 교육 담당자에게 문의해 주세요.')
APIRegistry.register('offline_test',OfflineProvider)
port=sys.argv[1]
sys.argv=['streamlit','run','frontend/app.py','--server.address','127.0.0.1','--server.port',port,
          '--server.headless','true','--browser.gatherUsageStats','false']
from streamlit.web import cli
cli.main()
'''


def main():
    root=Path(__file__).resolve().parents[1]
    original=Store(Settings(),'20261127T023017_c616a71e');before=originals(original)
    task=next(t for t in original.load_run()['tasks'] if t['task_id']==TASK_ID)
    directory=root/'outputs'/'education_llm_browser_fixture'/time.strftime('%Y%m%dT%H%M%S');directory.mkdir(parents=True,exist_ok=True)
    settings=Settings(overrides={'SQLITE_PATH':str(directory/'test.db'),'DATA_DIR':str(directory/'data')})
    fixture=Store(settings,'llm_browser_fixture')
    for doc in source_documents():fixture.put(doc)
    fixture.save_run({'root_url':'https://example.com/offline-llm-fixture','tasks':[task]})
    parent_before=fixture.load_run()
    bootstrap=directory/'serve_offline.py';bootstrap.write_text(BOOTSTRAP,encoding='utf-8')
    with socket.socket() as sock:sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
    environment={**os.environ,'SQLITE_PATH':str(directory/'test.db'),'DATA_DIR':str(directory/'data'),
        'OUTPUT_DIR':str(directory/'outputs'),'LLM_PROVIDER':'offline_test','LLM_ANALYSIS_MODEL':'offline-model',
        'ALLOW_EXTERNAL_LLM_PROCESSING':'true','EDUCATION_TEST_PROJECT_ROOT':str(root)}
    log=(directory/'streamlit.log').open('w',encoding='utf-8')
    process=subprocess.Popen([sys.executable,str(bootstrap),str(port)],cwd=root,env=environment,
        stdout=log,stderr=log,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    errors=[]
    try:
        for _ in range(60):
            try:
                with urllib.request.urlopen(f'http://127.0.0.1:{port}/_stcore/health',timeout=1) as response:
                    if response.status==200:break
            except OSError:time.sleep(.3)
        else:raise RuntimeError('Offline fixture Streamlit failed to start')
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='msedge',headless=True)
            page=browser.new_page(viewport={'width':1440,'height':1080},accept_downloads=True)
            page.on('pageerror',lambda e:errors.append(str(e)))
            page.goto(f'http://127.0.0.1:{port}',wait_until='domcontentloaded')
            page.get_by_role('button',name='정의된 업무 보기',exact=True).wait_for(timeout=60000)
            page.locator('[data-testid="stSidebar"] [data-testid="stExpander"] summary').filter(has_text='개별 활동 실험').click()
            page.get_by_role('button',name='교육 공지 실험실 열기',exact=True).click()
            page.get_by_role('heading',name='교육 공지 실험실',exact=True).wait_for(timeout=60000)
            page.get_by_role('tab',name='모델 공지 초안',exact=True).click()
            assert not fixture.events('api_attempt')
            page.get_by_role('button',name='기존 모델로 공지 초안 생성 (유료 호출 가능)',exact=True).click()
            page.get_by_role('textbox',name='초안 검토자 구분 이름',exact=True).wait_for(timeout=30000)
            page.get_by_role('textbox',name='초안 검토자 구분 이름',exact=True).fill('오프라인 브라우저 검증')
            page.get_by_role('textbox',name='서술 수정 요청(사실·일정 값 변경은 별도 원문/설정 수정 필요)',exact=True).fill('시연 안내라는 표현으로 문장을 다듬어 주세요')
            page.get_by_role('button',name='초안 반려·수정 요청 저장',exact=True).click()
            page.get_by_text('수정 요청을 저장했습니다. 재작성하려면 생성 버튼을 다시 누르세요. 지금은 모델을 호출하지 않았습니다.',exact=True).wait_for(timeout=30000)
            assert len(fixture.events('api_attempt'))==1
            page.get_by_role('button',name='기존 모델로 공지 초안 생성 (유료 호출 가능)',exact=True).click()
            page.get_by_role('textbox',name='초안 검토자 구분 이름',exact=True).wait_for(timeout=30000)
            page.get_by_role('textbox',name='초안 검토자 구분 이름',exact=True).fill('오프라인 브라우저 검증')
            page.get_by_text('모델의 서술과 원문 근거, 팀 시연시간 구분을 검토했습니다',exact=True).click()
            page.get_by_role('button',name='검토한 초안을 로컬 게시',exact=True).click()
            page.get_by_text('준비 완료 · 검토한 초안의 저장을 확인했습니다.',exact=True).wait_for(timeout=30000)
            page.reload(wait_until='domcontentloaded')
            page.get_by_role('button',name='정의된 업무 보기',exact=True).wait_for(timeout=60000)
            page.locator('[data-testid="stSidebar"] [data-testid="stExpander"] summary').filter(has_text='개별 활동 실험').click()
            page.get_by_role('button',name='교육 공지 실험실 열기',exact=True).click()
            page.get_by_role('heading',name='교육 공지 실험실',exact=True).wait_for(timeout=60000)
            page.get_by_role('tab',name='모델 공지 초안',exact=True).click()
            page.get_by_role('button',name='모델 초안 기록 다운로드',exact=True).wait_for(timeout=30000)
            with page.expect_download() as event:page.get_by_role('button',name='모델 초안 기록 다운로드',exact=True).click()
            target=root/'outputs/education_llm_offline_download.json';event.value.save_as(target)
            exported=json.loads(target.read_text(encoding='utf-8'));assert exported['status']=='PUBLISHED'
            page.get_by_role('tab',name='로컬 시연 게시판',exact=True).click()
            page.get_by_text('[LLM 초안 검토 후 로컬 게시]',exact=False).wait_for(timeout=30000)
            page.get_by_role('tab',name='로컬 시연 게시판',exact=True).scroll_into_view_if_needed()
            page.screenshot(path=str(root/'outputs/education_llm_offline_flow.png'))
            assert not errors and not page.locator('[data-testid="stException"]').count()
            browser.close()
        assert len(history(fixture)[1])==1 and list_drafts(fixture)[0]['status']=='PUBLISHED'
        assert fixture.load_run()==parent_before and originals(original)==before
        result={'offline_provider':True,'actual_llm_generation':False,'real_api_calls':0,'review_then_publish':True,
            'one_post':True,'parent_run_preserved':True,'originals_preserved':True,'survives_reload':True,
            'download_verified':True,'rejection_does_not_call_model':True,'explicit_regeneration':True,'page_errors':errors}
        atomic_json(root/'outputs/education_llm_validation.json',result);print(json.dumps(result,ensure_ascii=False))
    finally:
        process.terminate()
        try:process.wait(timeout=10)
        except subprocess.TimeoutExpired:process.kill();process.wait(timeout=5)
        log.close();fixture.db.close();original.db.close()


if __name__=='__main__':main()
