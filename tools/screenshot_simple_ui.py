"""Validate common task actions and definition tables without paid calls."""
import sys
import os
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from playwright.sync_api import sync_playwright
from knowledge_engine.storage import atomic_json,now


def main():
    with sync_playwright() as playwright:
        browser=playwright.chromium.launch(channel='msedge',headless=True)
        page=browser.new_page(viewport={'width':1280,'height':1100},device_scale_factor=1)
        errors=[];page.on('pageerror',lambda error:errors.append(str(error)))
        page.goto(os.environ.get('STREAMLIT_TEST_URL','http://127.0.0.1:8501'),wait_until='domcontentloaded')
        page.get_by_role('heading',name='회사 업무',exact=True).wait_for(timeout=30000)
        page.get_by_role('button',name='정의된 업무 보기',exact=True).click()
        summaries=page.locator('[data-testid="stMain"] [data-testid="stExpander"] summary')
        summaries.first.wait_for(timeout=30000);summaries.first.click()
        table=page.locator('table.task-definition').first
        table.wait_for(state='visible',timeout=10000)
        assert table.locator('tbody tr').count()==14
        assert table.locator('a').count()==0
        assert page.get_by_role('button',name='평가 보기',exact=True,include_hidden=True).count()==summaries.count()
        assert page.get_by_role('button',name='실행 범위 보기',exact=True,include_hidden=True).count()==summaries.count()
        page.screenshot(path='outputs/simple_mvp_preview.png',full_page=True)
        atomic_json('outputs/simple_mvp_browser_validation.json',{'at':now(),'table_rows':14,'source_links':0,
            'action_buttons':page.locator('[data-testid="stButton"] button').count(),'task_count':summaries.count(),'page_errors':errors,'company_fetches':0,'paid_calls':0})
        browser.close()
        if errors:raise RuntimeError(errors)
        print('Browser: common task actions, standard table 14 rows, no source links, no page errors')


if __name__=='__main__':main()
