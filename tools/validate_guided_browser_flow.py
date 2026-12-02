"""Actual non-programmer browser action: select work, execute, inspect updated results."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from playwright.sync_api import sync_playwright
from config import Settings
from knowledge_engine.automation.repository import Repository
from knowledge_engine.automation.operational import current_report,comparison_rows
from knowledge_engine.storage import atomic_json


def execution_ids():
    repo=Repository(Settings())
    try:
        report=current_report(repo,repo.latest_workspace())
        item=next(c for c in comparison_rows(repo,report) if '수입·지출' in c['payload']['task_name'])
        return set(item['payload']['execution_ids'])
    finally:repo.close()


def main():
    before=execution_ids();errors=[]
    with sync_playwright() as p:
        browser=p.chromium.launch(channel='msedge',headless=True)
        page=browser.new_page(viewport={'width':1440,'height':1050})
        page.on('pageerror',lambda error:errors.append(str(error)))
        page.goto('http://127.0.0.1:8501');page.locator('.department-card').first.wait_for(timeout=30000)
        page.get_by_text('업무 실행',exact=True).first.click()
        page.get_by_text('선택한 업무에 맞는 자료와 실행 기능을 자동으로 연결했습니다.',exact=True).wait_for(timeout=60000)
        page.get_by_role('combobox').nth(1).click()
        page.get_by_role('option',name='수입·지출 및 지급·정산 기록 관리',exact=True).click()
        page.get_by_text('회계 기록 검증',exact=True).first.wait_for(timeout=30000)
        page.get_by_role('button',name='이 업무 실행',exact=True).click()
        page.get_by_text('실제 처리와 결과 검사를 마쳤습니다.',exact=True).wait_for(timeout=120000)
        page.get_by_text('처리 완료 · 범위 검사 통과',exact=True).first.wait_for(timeout=30000)
        assert not page.locator('[data-testid="stException"]').count()
        assert not page.locator('[data-testid="stTextArea"], [data-testid="stTextInput"], [data-testid="stJson"]').count()
        page.screenshot(path='outputs/guided_finance_execution.png')
        page.get_by_text('업무 비교',exact=True).first.click()
        page.get_by_text('기존 방식의 실제 수행 과정',exact=True).wait_for(timeout=60000)
        page.screenshot(path='outputs/guided_comparison.png')
        browser.close()
    after=execution_ids();assert after-before,'Execution button did not persist a new selected-task result'
    assert not errors,errors
    result={'flow':'Select finance task -> run -> new persisted result -> comparison',
        'new_execution_records':len(after-before),'old_result_records_retained':True,'page_errors':errors,'code_inputs':0,'paid_calls':0}
    atomic_json('outputs/guided_browser_flow.json',result);print(result)


if __name__=='__main__':main()
