"""Local browser smoke test against the existing app; no collection or paid calls."""
import hashlib
from copy import deepcopy
import json
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from playwright.sync_api import sync_playwright
from config import Settings
from knowledge_engine.storage import Store, atomic_json
from knowledge_engine.education_agent import TASK_ID, SESSIONS, extract_inputs, history, execute


def originals(store):
    result={table:hashlib.sha256(json.dumps(store.db.execute('SELECT * FROM '+table+' ORDER BY rowid').fetchall(),ensure_ascii=False).encode()).hexdigest()
            for table in ('runs','sources','source_versions')}
    for name in ('task_definitions.json','department_task_inventory.json','standard_task_profiles.json','run.json'):
        path=Path('outputs')/store.run_id/name
        if path.exists():result[name]=hashlib.sha256(path.read_bytes()).hexdigest()
    return result


def main():
    store=Store(Settings(),'20261127T023017_c616a71e');before=originals(store)
    packets=extract_inputs(store.documents());packet=packets[SESSIONS[0]]
    mixed=deepcopy(packet);mixed['fields']['practice']=packets[SESSIONS[1]]['fields']['practice']
    mismatch=execute(store,SESSIONS[0],packet=mixed,trigger='validation_script')
    assert mismatch['status']=='HELD' and any('다른 회차' in r for r in mismatch['reasons'])
    errors=[]
    with sync_playwright() as p:
        browser=p.chromium.launch(channel='msedge',headless=True)
        page=browser.new_page(viewport={'width':1440,'height':1080})
        page.on('pageerror',lambda e:errors.append(str(e)))
        page.goto('http://127.0.0.1:8502',wait_until='domcontentloaded')
        page.get_by_role('button',name='정의된 업무 보기',exact=True).wait_for(timeout=60000)
        page.get_by_role('button',name='정의된 업무 보기',exact=True).click()
        page.locator('[data-testid="stSidebar"] [data-testid="stExpander"] summary').filter(has_text='개별 활동 실험').click()
        page.get_by_role('button',name='교육 공지 실험실 열기',exact=True).click()
        page.get_by_role('heading',name='교육 공지 실험실',exact=True).wait_for(timeout=60000)
        page.get_by_role('tab',name='시험 실행',exact=True).click()
        page.get_by_text('실제 저장 자료',exact=True).first.click()
        page.get_by_role('button',name='검증 후 로컬 게시',exact=True).click()
        page.get_by_text('보류 · 공지를 새로 생성하지 않았습니다.',exact=True).wait_for(timeout=60000)
        page.get_by_role('button',name='검증 후 로컬 게시',exact=True).scroll_into_view_if_needed()
        page.screenshot(path='outputs/education_real_held.png')
        assert not [x for x in history(store)[1] if not x['demo'] and not x['input_snapshot'].get('team_schedule')]
        page.get_by_text('시연용 합성 데이터',exact=True).first.click()
        page.get_by_text('시연용: 날짜·시각·준비물·제출 지침을 포함한 합성 입력입니다. 회사의 실제 공지가 아닙니다.',exact=True).wait_for()
        page.get_by_role('button',name='검증 후 로컬 게시',exact=True).click()
        page.get_by_text('준비 완료 · 공지 저장 확인',exact=False).wait_for(timeout=60000)
        page.get_by_role('button',name='검증 후 로컬 게시',exact=True).click()
        page.get_by_text('준비 완료 · 공지 저장 확인 · 기존 공지 재사용',exact=True).wait_for(timeout=60000)
        page.get_by_role('tab',name='로컬 시연 게시판',exact=True).click()
        page.get_by_text('[시연용 합성 데이터] EDU-2026-H1-11 실습 준비 및 참가자 공지',exact=False).wait_for()
        page.get_by_role('tab',name='로컬 시연 게시판',exact=True).scroll_into_view_if_needed()
        page.screenshot(path='outputs/education_demo_ready.png')
        assert not errors
        assert not page.locator('[data-testid="stException"]').count()
        assert not page.evaluate('document.documentElement.scrollWidth > window.innerWidth')
        page.reload(wait_until='domcontentloaded')
        page.get_by_role('button',name='정의된 업무 보기',exact=True).wait_for(timeout=60000)
        page.locator('[data-testid="stSidebar"] [data-testid="stExpander"] summary').filter(has_text='개별 활동 실험').click()
        page.get_by_role('button',name='교육 공지 실험실 열기',exact=True).click()
        page.get_by_role('heading',name='교육 공지 실험실',exact=True).wait_for(timeout=60000)
        page.get_by_role('tab',name='로컬 시연 게시판',exact=True).click()
        page.get_by_text('[시연용 합성 데이터] EDU-2026-H1-11 실습 준비 및 참가자 공지',exact=False).wait_for()
        browser.close()
    runs,posts=history(store)
    assert len([x for x in posts if x['demo']])==1
    preserved=before==originals(store);assert preserved
    result={'run_id':store.run_id,'task_id':TASK_ID,'originals_preserved':preserved,
        'actual_11_fields':{k:[x['value'] for x in v] for k,v in packet['fields'].items()},
        'real_11_status':next(r['status'] for r in runs if not r['demo']),
        'real_11_reasons':next(r['reasons'] for r in runs if not r['demo']),
        'actual_12_in_11_status':mismatch['status'],'actual_12_in_11_reasons':mismatch['reasons'],
        'demo_status':next(r['status'] for r in runs if r['demo']),
        'demo_post_count':len([x for x in posts if x['demo']]),'page_errors':errors,
        'survives_reload':True,'collection_started':False,'paid_calls':0}
    atomic_json('outputs/education_mvp_validation.json',result)
    print(json.dumps({k:v for k,v in result.items() if k!='actual_11_fields'},ensure_ascii=False,indent=2))
    store.db.close()


if __name__=='__main__':main()
