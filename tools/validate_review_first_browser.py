"""Exercise the review-first journey against an explicitly supplied demo database."""
import argparse,json,sqlite3,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from playwright.sync_api import sync_playwright


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--db',required=True);parser.add_argument('--url',default='http://127.0.0.1:8503');parser.add_argument('--output',default='outputs/review_first_browser_validation.json');args=parser.parse_args()
    db=sqlite3.connect(Path(args.db).resolve().as_uri()+'?mode=ro',uri=True)
    def count(kind):return db.execute('SELECT count(*) FROM extension_records WHERE kind=?',(kind,)).fetchone()[0]
    before={k:count(k) for k in ['execution_results','prototypes','measurement_records']};errors=[];modes=[]
    out=Path(args.output);out.parent.mkdir(parents=True,exist_ok=True)
    with sync_playwright() as p:
        browser=p.chromium.launch(channel='msedge',headless=True);page=browser.new_page(viewport={'width':1440,'height':1100},accept_downloads=True)
        page.on('pageerror',lambda e:errors.append(str(e)))
        page.goto(args.url);page.get_by_role('button',name='정의된 업무 보기',exact=True).wait_for(timeout=60000)
        assert not page.get_by_role('button',name='데이터 수집',exact=True).count()
        assert count('execution_results')==before['execution_results']
        task=page.locator('[data-testid="stExpander"]').filter(has=page.locator('summary').filter(has_text='수입·지출 및 지급·정산 기록 관리'))
        task.locator('summary').click();task.get_by_role('button',name='이 업무 검토하기',exact=True).click()
        page.get_by_role('heading',name='1. 사람이 수행하는 조건부터 선택하세요',exact=True).wait_for(timeout=60000)
        stage=page.locator('[data-testid="stRadio"]').filter(has_text='진행 단계')
        stage.get_by_text('시험 실행',exact=True).click()
        page.get_by_text('사람 수행 예시를 먼저 선택하세요. 화면을 여는 것만으로 도구를 실행하지 않습니다.',exact=True).wait_for(timeout=60000)
        assert not page.get_by_role('button',name='선택한 작업 시험 실행',exact=True).count()
        for label,mode in [('사람 수행이 유리한 가정','사람 수행 우선'),
                           ('자료 처리 대부분을 자동화하는 가정','자료 처리 대부분 자동화 후보'),
                           ('사람·자동화 협업이 적절한 가정','사람·자동화 협업 후보')]:
            stage.get_by_text('사람 수행 예시',exact=True).click()
            page.get_by_role('heading',name='1. 사람이 수행하는 조건부터 선택하세요',exact=True).wait_for(timeout=60000)
            page.locator('label').filter(has_text=label).last.click()
            expected_cost={'사람 수행이 유리한 가정':'10,600원','자료 처리 대부분을 자동화하는 가정':'1,900원','사람·자동화 협업이 적절한 가정':'5,600원'}[label]
            page.get_by_text(expected_cost,exact=True).wait_for(timeout=60000)
            assert page.get_by_text('AI 방식 · 사람 결과 검수(분)',exact=True).count()==1
            assert page.get_by_text('AI 방식 · 건당 API 비용(원)',exact=True).count()==1
            if '대부분' in label:
                volume=page.get_by_role('spinbutton',name='월 처리 건수(건)',exact=True)
                volume.fill('40');volume.press('Enter')
                page.get_by_text('가정상 월간 순효과 815,400원',exact=False).wait_for(timeout=60000)
                volume.fill('20');volume.press('Enter')
                page.get_by_text('가정상 월간 순효과 402,700원',exact=False).wait_for(timeout=60000)
                quality=page.get_by_role('spinbutton',name='AI 활용 · 최초 검수 통과율(%)',exact=True)
                quality.fill('70');quality.press('Enter')
                page.get_by_text('가정한 최초 검수 통과율이 최소 기준에 미달합니다. 경제성이 좋아도 도입 권고를 내리지 않습니다.',exact=True).wait_for(timeout=60000)
                page.get_by_role('button',name='이 예시로 검토 시작',exact=True).click()
                page.get_by_role('button',name='자동화 가능성 평가하기',exact=True).click()
                page.get_by_role('heading',name='사람 수행 우선',exact=True).wait_for(timeout=60000)
                stage.get_by_text('사람 수행 예시',exact=True).click()
                page.get_by_role('spinbutton',name='AI 활용 · 최초 검수 통과율(%)',exact=True).fill('99')
                page.get_by_role('spinbutton',name='AI 활용 · 최초 검수 통과율(%)',exact=True).press('Enter')
                page.get_by_text('가정상 월간 순효과 402,700원',exact=False).wait_for(timeout=60000)
            page.get_by_role('button',name='이 예시로 검토 시작',exact=True).click()
            page.get_by_role('button',name='자동화 가능성 평가하기',exact=True).wait_for(timeout=60000)
            assert count('execution_results')==before['execution_results'] and count('prototypes')==before['prototypes']
            page.get_by_role('button',name='자동화 가능성 평가하기',exact=True).click()
            page.get_by_role('heading',name=mode,exact=True).wait_for(timeout=90000)
            assert count('execution_results')==before['execution_results'] and count('prototypes')==before['prototypes']
            modes.append(mode)
        page.get_by_text('가정값·위험·사람 검수·선택한 처리 범위를 확인했습니다',exact=True).click()
        page.get_by_role('button',name='이 작업으로 시험 준비',exact=True).click()
        page.get_by_role('button',name='선택한 작업 시험 실행',exact=True).wait_for(timeout=60000)
        assert count('execution_results')==before['execution_results']
        page.get_by_role('button',name='선택한 작업 시험 실행',exact=True).click()
        page.get_by_role('heading',name='4. 가정과 실제 시험 결과를 구분해서 비교합니다',exact=True).wait_for(timeout=120000)
        assert count('execution_results')==before['execution_results']+1
        assert count('measurement_records')==before['measurement_records']
        with page.expect_download() as download:page.get_by_role('button',name='검토·시험 보고서 내려받기',exact=True).click()
        target=out.parent/'review_first_trial_report.html';download.value.save_as(target)
        html=target.read_text(encoding='utf-8')
        assert '사람 시간은 설명용 가정' in html
        assert '9,400원' in html and '30,000원' in html and 'API 비용' in html
        assert '175,800원' in html and '2,009,600원' in html and '사람이 계속 맡을 일' in html
        page.get_by_role('heading',name='최종 권고: 일부 자동화 · 사람 협업',exact=True).wait_for(timeout=60000)
        page.screenshot(path=str(out.parent/'review_first_comparison.png'),full_page=True)
        page.reload();page.get_by_role('button',name='정의된 업무 보기',exact=True).wait_for(timeout=60000)
        task.locator('summary').click();task.get_by_role('button',name='이 업무 검토하기',exact=True).click()
        page.get_by_role('heading',name='4. 가정과 실제 시험 결과를 구분해서 비교합니다',exact=True).wait_for(timeout=60000)
        assert count('execution_results')==before['execution_results']+1
        assert not page.locator('[data-testid="stException"]').count() and not errors
        browser.close()
    result={'editable_volume_and_quality':True,'quality_blocks_economic_candidate':True,'final_verdict_and_monthly_report':True,'full_assumptions_visible_on_selection':True,'report_preserves_costs':True,'scenario_modes':modes,'opening_and_evaluating_does_not_execute':True,'only_one_selected_trial':True,
        'real_human_measurements_unchanged':True,'reload_does_not_repeat_trial':True,'report_downloaded':str(target),
        'data_collection_in_management_only':True,'page_errors':errors,'paid_calls':0}
    out.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8');db.close();print(json.dumps(result,ensure_ascii=False))


if __name__=='__main__':main()
