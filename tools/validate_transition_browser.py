"""Local Edge UI smoke test. Never starts company collection or a paid model."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from playwright.sync_api import sync_playwright
from knowledge_engine.storage import atomic_json


def main():
    screens=[]
    with sync_playwright() as p:
        browser=p.chromium.launch(channel='msedge',headless=True)
        page=browser.new_page(viewport={'width':1440,'height':1050});errors=[]
        page.on('pageerror',lambda error:errors.append(str(error)))
        page.goto('http://127.0.0.1:8501',wait_until='domcontentloaded')
        page.get_by_role('heading',name='회사 업무',exact=True).wait_for(timeout=30000)
        page.locator('.department-card').first.wait_for(timeout=30000)
        ready={'전환 현황':'현재 적용할 업무 구조','자동화 평가':'프로그램이 맡을 일',
            '업무 실행':'선택한 업무에 맞는 자료와 실행 기능을 자동으로 연결했습니다.',
            '업무 비교':'기존 방식의 실제 수행 과정','기업 분석 보고서':'부서별 최종 운영 방식'}
        for title in ['전환 현황','자동화 평가','업무 실행','업무 비교','기업 분석 보고서']:
            page.get_by_text(title,exact=True).first.click()
            page.get_by_role('heading',name=title,exact=True).wait_for(timeout=30000)
            page.get_by_text(ready[title],exact=True).wait_for(timeout=60000)
            page.get_by_role('button',name='전체 업무표 내려받기',exact=True).wait_for(timeout=60000)
            page.wait_for_timeout(600)
            exception=page.locator('[data-testid="stException"]').count()
            assert not exception,title
            assert page.locator('[data-testid="stTextArea"], [data-testid="stTextInput"], [data-testid="stJson"]').count()==0
            screens.append({'page':title,'exceptions':exception,'code_inputs':0})
            if title=='자동화 평가':page.screenshot(path='outputs/guided_assessment.png')
            if title=='업무 실행':page.screenshot(path='outputs/guided_execution.png')
        page.screenshot(path='outputs/transition_desktop.png',full_page=False)
        browser.close()
    assert not errors,errors
    atomic_json('outputs/transition_browser_validation.json',{'screens':screens,'page_errors':errors,'collection_started':False,'paid_calls':0})
    print(screens)


if __name__=='__main__':main()
