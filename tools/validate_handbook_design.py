"""Local-only responsive reader checks; no collection or model requests."""
import sys
import os
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from playwright.sync_api import sync_playwright
from knowledge_engine.storage import atomic_json


def main():
    results=[]
    with sync_playwright() as playwright:
        browser=playwright.chromium.launch(channel='msedge',headless=True)
        for name,width,height in [('desktop',1440,1100),('tablet',820,1180),('mobile',390,844)]:
            page=browser.new_page(viewport={'width':width,'height':height},device_scale_factor=1)
            errors=[];page.on('pageerror',lambda error:errors.append(str(error)))
            page.goto(os.environ.get('STREAMLIT_TEST_URL','http://127.0.0.1:8501'),wait_until='domcontentloaded')
            page.get_by_role('heading',name='회사 업무',exact=True).wait_for(timeout=30000)
            page.locator('.department-card').first.wait_for()
            if name=='mobile':
                page.locator('[data-testid="stExpandSidebarButton"]').click()
                page.locator('.side-link').first.wait_for(state='visible')
                page.locator('[data-testid="stSidebar"] button').filter(has_text='keyboard_double_arrow_left').first.click()
            page.get_by_role('button',name='정의된 업무 보기',exact=True).click()
            summaries=page.locator('[data-testid="stMain"] [data-testid="stExpander"] summary')
            summaries.first.wait_for();count=summaries.count()
            summaries.first.click()
            table=page.locator('table.task-definition').first
            table.wait_for(state='visible')
            assert table.locator('tbody tr').count()==14
            assert table.locator('a').count()==0
            assert page.get_by_role('button',name='평가 보기',exact=True,include_hidden=True).count()==summaries.count()
            assert page.get_by_role('button',name='실행 범위 보기',exact=True,include_hidden=True).count()==summaries.count()
            overflow=page.evaluate('document.documentElement.scrollWidth > window.innerWidth')
            assert not overflow,f'{name}: horizontal page overflow'
            if name=='desktop':
                card=page.locator('.department-card').last
                anchor=card.get_attribute('href')
                card.click();page.wait_for_timeout(400)
                assert page.locator(anchor).count()==1
            page.locator('.cover').scroll_into_view_if_needed()
            page.wait_for_timeout(300)
            page.screenshot(path=f'outputs/handbook_{name}.png',full_page=True)
            table.scroll_into_view_if_needed()
            page.screenshot(path=f'outputs/handbook_{name}_definition.png')
            assert not errors,errors
            results.append({'viewport':name,'width':width,'tasks':count,'table_rows':14,
                'action_buttons':page.locator('[data-testid="stButton"] button').count(),'horizontal_overflow':overflow,'page_errors':errors})
            page.close()
        browser.close()
    atomic_json('outputs/handbook_ui_validation.json',{'screens':results,'paid_calls':0,'collection_started':False})
    print(results)


if __name__=='__main__':main()
