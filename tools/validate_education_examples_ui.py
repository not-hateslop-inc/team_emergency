"""Check synthetic comparisons and JSON provenance in the existing local app."""
import json
import re
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from playwright.sync_api import sync_playwright
from config import Settings
from knowledge_engine.storage import Store,atomic_json
from knowledge_engine.education_examples import load_examples
from tools.validate_education_ui import originals


def main():
    store=Store(Settings(),'20261127T023017_c616a71e');before=originals(store)
    tables=('education_executions','education_measurements','education_reports')
    counts={name:store.db.execute('SELECT count(*) FROM '+name).fetchone()[0] for name in tables}
    errors=[]
    with sync_playwright() as p:
        browser=p.chromium.launch(channel='msedge',headless=True)
        page=browser.new_page(viewport={'width':1440,'height':1080},accept_downloads=True)
        page.on('pageerror',lambda e:errors.append(str(e)))
        page.goto('http://127.0.0.1:8502',wait_until='domcontentloaded')
        page.get_by_role('button',name='정의된 업무 보기',exact=True).wait_for(timeout=60000)
        page.locator('[data-testid="stSidebar"] [data-testid="stExpander"] summary').filter(has_text='개별 활동 실험').click()
        page.get_by_role('button',name='교육 공지 실험실 열기',exact=True).click()
        page.get_by_role('heading',name='교육 공지 실험실',exact=True).wait_for(timeout=60000)
        page.get_by_role('tab',name='비교 예시',exact=True).click()
        page.get_by_role('button',name='비교 예시 4개 불러오기',exact=True).click()
        page.get_by_text('합성 예시 4개 준비 완료 · 재실행해도 중복되지 않습니다.',exact=True).wait_for(timeout=30000)
        page.get_by_text('살펴볼 합성 사례',exact=True).wait_for(state='attached',timeout=30000)
        page.get_by_role('tab',name='비교 예시',exact=True).click()
        for title,expected in [('C · 검토·수정 부담과 비용 증가','-300초 절감'),
                               ('B · 빠르지만 정확도·예외 처리 저하','-20%p (AI-기존)'),
                               ('D · 시간만 있고 비용·검수 결과 미측정','일부 항목이 미측정입니다. 확보한 항목만 계산하며 전체 경제성·품질 판단은 보류합니다.')]:
            page.get_by_role('combobox',name=re.compile('살펴볼 합성 사례')).click()
            page.get_by_role('option',name=title,exact=True).click()
            page.get_by_text(expected,exact=False).first.wait_for(timeout=30000)
        with page.expect_download() as event:
            page.get_by_role('button',name='합성 예시 보고서 다운로드',exact=True).click()
        path=Path('outputs/education_example_report_download.json').resolve();event.value.save_as(path)
        exported=json.loads(path.read_text(encoding='utf-8'))
        assert exported['kind']=='synthetic_example' and not exported['company_observation']
        assert exported['comparison']['metrics']['cost_saved_krw'] is None
        page.get_by_role('combobox',name=re.compile('살펴볼 합성 사례')).click()
        page.get_by_role('option',name='B · 빠르지만 정확도·예외 처리 저하',exact=True).click()
        page.get_by_text('-20%p (AI-기존)',exact=True).wait_for(timeout=30000)
        page.get_by_role('combobox',name=re.compile('살펴볼 합성 사례')).scroll_into_view_if_needed()
        page.screenshot(path='outputs/education_comparison_examples.png')
        assert not page.locator('[data-testid="stException"]').count() and not errors
        page.reload(wait_until='domcontentloaded')
        page.get_by_role('button',name='정의된 업무 보기',exact=True).wait_for(timeout=60000)
        page.locator('[data-testid="stSidebar"] [data-testid="stExpander"] summary').filter(has_text='개별 활동 실험').click()
        page.get_by_role('button',name='교육 공지 실험실 열기',exact=True).click()
        page.get_by_role('heading',name='교육 공지 실험실',exact=True).wait_for(timeout=60000)
        page.get_by_role('tab',name='비교 예시',exact=True).click()
        page.get_by_role('combobox',name=re.compile('살펴볼 합성 사례')).wait_for()
        browser.close()
    assert len(load_examples(store))==4 and before==originals(store)
    assert counts=={name:store.db.execute('SELECT count(*) FROM '+name).fetchone()[0] for name in tables}
    result={'examples':4,'synthetic_only':True,'actual_records_unchanged':True,'originals_preserved':True,
            'download_marks_synthetic':True,'missing_remains_null':True,'survives_reload':True,'page_errors':errors,'paid_calls':0}
    atomic_json('outputs/education_examples_validation.json',result)
    print(json.dumps(result,ensure_ascii=False));store.db.close()


if __name__=='__main__':main()
