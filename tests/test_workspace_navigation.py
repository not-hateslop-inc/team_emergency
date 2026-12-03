import json
from pathlib import Path
import pytest
from streamlit.testing.v1 import AppTest
from test_transition_mvp import system
from test_guided_results import support_library
from test_operational_reuse import add_second_task
from knowledge_engine.automation import adoption as flow
from knowledge_engine.automation import operational as op


def app_for(repo,monkeypatch):
    monkeypatch.setenv('SQLITE_PATH',str(repo.settings.path('SQLITE_PATH','')))
    monkeypatch.setenv('DATA_DIR',str(repo.settings.path('DATA_DIR','')))
    monkeypatch.setenv('ALLOW_EXTERNAL_LLM_PROCESSING','false')
    return AppTest.from_file(str(Path(__file__).resolve().parents[1]/'frontend/app.py'),default_timeout=30).run()


def press(app,label):
    next(b for b in app.button if b.label==label).click().run();assert not app.exception and not app.error


def test_all_tasks_share_one_review_entry_and_selection_survives_pages(system,monkeypatch):
    repo,_,state=system;second=add_second_task(repo);state=repo.legacy('fixture')
    app=app_for(repo,monkeypatch)
    assert not app.exception and not app.tabs
    for task in state['tasks']:assert app.button(key='task_review_'+task['task_id'])
    app.button(key='task_review_'+second).click().run()
    assert not app.exception and app.radio(key='company_workspace_page').value=='업무별 진행'
    assert app.selectbox(key='workspace_task_id').value==second
    app.radio(key='company_workspace_page').set_value('기업 분석 보고서').run()
    app.radio(key='company_workspace_page').set_value('업무별 진행').run()
    assert not app.exception and app.selectbox(key='workspace_task_id').value==second
    assert not repo.list('fixture','execution_results')


def test_browsing_every_page_and_stage_never_runs_tools(system,monkeypatch):
    repo,_,_=system
    monkeypatch.setattr(op,'run_target',lambda *a,**kw:pytest.fail('Opening a screen must not execute'))
    monkeypatch.setattr(op,'complete_company',lambda *a,**kw:pytest.fail('No automatic whole-company execution'))
    app=app_for(repo,monkeypatch)
    assert app.button(key='manage_collection') in app.sidebar.button
    app.radio(key='company_workspace_page').set_value('업무별 진행').run()
    for stage in ['사람 수행 예시','자동화 평가','시험 실행','비교·보고서']:
        app.radio(key='adoption_stage').set_value(stage).run()
        assert not app.exception and not app.error
    app.radio(key='company_workspace_page').set_value('기업 분석 보고서').run()
    assert not app.exception and not repo.list('fixture','execution_results') and not repo.list('fixture','operational_assessments')


def test_complete_review_then_one_trial_and_report(system,monkeypatch):
    repo,_,state=system;support_library(repo,state);tid=state['tasks'][0]['task_id']
    app=app_for(repo,monkeypatch);app.button(key='task_review_'+tid).click().run()
    app.radio(key='human_case_'+tid).set_value('hybrid')
    press(app,'이 예시로 검토 시작')
    assert not repo.list('fixture','execution_results') and not repo.list('fixture','operational_assessments')
    press(app,'자동화 가능성 평가하기')
    assert not repo.list('fixture','execution_results') and not repo.list('fixture','prototypes')
    app.checkbox[0].check();press(app,'이 작업으로 시험 준비')
    assert not repo.list('fixture','execution_results')
    press(app,'선택한 작업 시험 실행')
    assert len(repo.list('fixture','execution_results'))==1 and len(repo.list('fixture','adoption_trials'))==1
    assert app.radio(key='adoption_stage').value=='비교·보고서'
    assert any('가정상 차이를 실제 절감률' in x.value for x in app.warning)
    assert any(x.label=='검토·시험 보고서 내려받기' for x in app.get('download_button'))
    app.run();assert len(repo.list('fixture','execution_results'))==1
    app.radio(key='company_workspace_page').set_value('기업 분석 보고서').run()
    app.radio(key='company_workspace_page').set_value('업무별 진행').run()
    assert app.radio(key='adoption_stage').value=='비교·보고서'
    trial=repo.list('fixture','adoption_trials')[0];report=flow.trial_report(repo,trial['id'])
    assert report['actual_human_time'] is None and report['actual_cost_saving'] is None
    assert '설명용 가정' in flow.report_html(report)


def test_unsupported_task_stays_human_even_in_automation_scenario(system,monkeypatch):
    repo,_,state=system;tid=state['tasks'][0]['task_id'];app=app_for(repo,monkeypatch)
    app.button(key='task_review_'+tid).click().run();app.radio(key='human_case_'+tid).set_value('automation_favored')
    press(app,'이 예시로 검토 시작');press(app,'자동화 가능성 평가하기')
    assert any('현재 실행 가능한 보조 기능 없음' in x.value for x in app.info)
    assert not any(b.label=='이 작업으로 시험 준비' for b in app.button)
    assert not repo.list('fixture','execution_results')


def test_lab_is_separate_and_back_restores_normal_page(system,monkeypatch):
    repo,_,_=system;app=app_for(repo,monkeypatch)
    app.radio(key='company_workspace_page').set_value('업무별 진행').run()
    app.button(key='open_education_lab').click().run()
    assert not app.exception and app.radio(key='company_workspace_page').value is None
    assert any(x.value=='교육 공지 실험실' for x in app.title)
    app.button(key='close_education_lab').click().run()
    assert not app.exception and app.radio(key='company_workspace_page').value=='업무별 진행'


def test_empty_workspace_has_a_clear_message(system,monkeypatch):
    repo,_,_=system;state=repo.legacy('fixture');state['tasks']=[];state['task_groups']=[]
    with repo.db:repo.db.execute('UPDATE runs SET value=? WHERE id=?',(json.dumps(state),'fixture'))
    app=app_for(repo,monkeypatch);app.radio(key='company_workspace_page').set_value('업무별 진행').run()
    assert not app.exception and any('아직 정의된 업무가 없습니다' in x.value for x in app.info)


def test_legacy_execution_report_is_history_not_new_adoption(system,monkeypatch):
    repo,_,state=system;support_library(repo,state);op.complete_company(repo,'fixture')
    app=app_for(repo,monkeypatch);app.radio(key='company_workspace_page').set_value('기업 분석 보고서').run()
    assert not app.exception and any('새 흐름에서 완료된 시험이 없습니다' in x.value for x in app.info)
    assert any(x.label=='이전 자동 실행 방식의 저장 보고서' for x in app.expander)
    assert not repo.list('fixture','adoption_trials')


def test_example_click_immediately_shows_full_settings_without_saving(system,monkeypatch):
    repo,_,state=system;tid=state['tasks'][0]['task_id'];app=app_for(repo,monkeypatch)
    app.button(key='task_review_'+tid).click().run()
    for key,cost in [('human_favored','10,600원'),('automation_favored','1,900원'),('hybrid','5,600원')]:
        app.radio(key='human_case_'+tid).set_value(key).run()
        assert not app.exception
        tables=' '.join(str(t.value.to_dict()) for t in app.table)
        assert cost in tables and '사람 결과 검수' in tables and 'API 비용' in tables
        assert any('이 가정' in i.value for i in app.info)
    assert not repo.list('fixture','human_scenarios')
    assert not repo.list('fixture','execution_results')


def test_edit_planning_is_saved_and_quality_gates_recommendation(system,monkeypatch):
    repo,_,state=system;support_library(repo,state);tid=state['tasks'][0]['task_id']
    app=app_for(repo,monkeypatch);app.button(key='task_review_'+tid).click().run()
    app.radio(key='human_case_'+tid).set_value('automation_favored').run()
    app.number_input(key='plan_'+tid+'_automation_favored_monthly_volume').set_value(40).run()
    app.number_input(key='plan_'+tid+'_automation_favored_assisted_pass_percent').set_value(70.0).run()
    assert not repo.list('fixture','human_scenarios') and not repo.list('fixture','execution_results')
    press(app,'이 예시로 검토 시작');press(app,'자동화 가능성 평가하기')
    a=flow.current_assessment(repo,'fixture',tid)
    assert a['payload']['scenario_snapshot']['scenario']['planning']['monthly_volume']==40
    assert a['payload']['scenario_recommendation']['mode']=='HUMAN_ONLY'
    assert not repo.list('fixture','execution_results')


def test_restore_preset_changes_preview_only_and_keeps_saved_history(system,monkeypatch):
    repo,_,state=system;tid=state['tasks'][0]['task_id']
    flow.select_scenario(repo,'fixture',tid,'hybrid',{**flow.SCENARIOS['hybrid']['planning'],'monthly_volume':40})
    saved=flow.current_scenario(repo,'fixture',tid)
    app=app_for(repo,monkeypatch);app.button(key='task_review_'+tid).click().run()
    app.radio(key='adoption_stage').set_value('사람 수행 예시').run()
    key='plan_'+tid+'_hybrid_monthly_volume'
    assert app.number_input(key=key).value==40
    press(app,'예시 기본값으로 되돌리기')
    assert app.number_input(key=key).value==20
    assert flow.current_scenario(repo,'fixture',tid)['id']==saved['id']
    assert flow.current_scenario(repo,'fixture',tid)['payload']['scenario']['planning']['monthly_volume']==40
    assert not repo.list('fixture','execution_results')
    assert any(m.label=='가정 월간 순효과' and m.value=='175,800원' for m in app.metric)
    assert any(m.label=='가정 투자비 회수' and m.value=='0.57개월' for m in app.metric)
