"""Read-only review-flow UI smoke test; no assessment or trial buttons are clicked."""
import os,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from playwright.sync_api import sync_playwright
from knowledge_engine.storage import atomic_json


def main():
    errors=[];screens=[]
    with sync_playwright() as p:
        browser=p.chromium.launch(channel='msedge',headless=True);page=browser.new_page(viewport={'width':1440,'height':1050})
        page.on('pageerror',lambda error:errors.append(str(error)))
        page.goto(os.environ.get('STREAMLIT_TEST_URL','http://127.0.0.1:8501'))
        page.get_by_role('heading',name='회사 업무',exact=True).wait_for(timeout=60000)
        for title in ['업무별 진행','기업 분석 보고서']:
            page.locator('[data-testid="stSidebar"]').get_by_text(title,exact=True).click()
            page.get_by_role('heading',name=title,exact=True).wait_for(timeout=60000)
            assert not page.locator('[data-testid="stException"]').count()
            screens.append(title)
        browser.close()
    assert not errors
    result={'screens':screens,'page_errors':errors,'assessment_started':False,'trial_started':False,'paid_calls':0}
    atomic_json('outputs/transition_browser_validation.json',result);print(result)


if __name__=='__main__':main()
