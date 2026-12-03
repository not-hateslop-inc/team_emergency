import json
from pathlib import Path
from streamlit.testing.v1 import AppTest
from test_transition_mvp import system
from test_guided_results import support_library
from test_operational_reuse import add_second_task
from knowledge_engine.automation.operational import complete_company


def app_for(repo,monkeypatch):
    monkeypatch.setenv('SQLITE_PATH',str(repo.settings.path('SQLITE_PATH','')))
    monkeypatch.setenv('DATA_DIR',str(repo.settings.path('DATA_DIR','')))
    monkeypatch.setenv('ALLOW_EXTERNAL_LLM_PROCESSING','false')
    return AppTest.from_file(str(Path(__file__).resolve().parents[1]/'frontend/app.py'),default_timeout=30).run()


def test_all_tasks_have_same_entry_points_and_selection_survives_pages(system,monkeypatch):
    repo,_,state=system;support_library(repo,state);second=add_second_task(repo)
    state=repo.legacy('fixture');state['tasks'][1]['department_name']='Another Department'
    with repo.db:repo.db.execute('UPDATE runs SET value=? WHERE id=?',(json.dumps(state),'fixture'))
    complete_company(repo,'fixture');app=app_for(repo,monkeypatch)
    assert not app.exception and not app.tabs
    for task in state['tasks']:
        for page in ['자동화 평가','업무 실행','업무 비교']:assert app.button(key='task_link_'+task['task_id']+'_'+page)
    app.button(key='task_link_'+second+'_업무 실행').click().run()
    assert not app.exception and not app.error
    assert app.radio(key='company_workspace_page').value=='업무 실행'
    assert app.selectbox(key='workspace_task_id').value==second
    assert app.selectbox(key='workspace_department').value=='Another Department'
    for page in ['자동화 평가','업무 비교']:
        app.radio(key='company_workspace_page').set_value(page).run()
        assert not app.exception and app.selectbox(key='workspace_task_id').value==second
    app.radio(key='company_workspace_page').set_value('업무 핸드북').run()
    app.radio(key='company_workspace_page').set_value('업무 비교').run()
    assert not app.exception and app.selectbox(key='workspace_task_id').value==second
    app.selectbox(key='workspace_department').set_value('Fixture Department').run()
    assert not app.exception and app.selectbox(key='workspace_task_id').value==state['tasks'][0]['task_id']


def test_unavailable_task_explains_scope_instead_of_hiding_page(system,monkeypatch):
    repo,_,_=system;complete_company(repo,'fixture');app=app_for(repo,monkeypatch)
    app.radio(key='company_workspace_page').set_value('업무 실행').run()
    assert not app.exception and not app.error
    assert any(x.value=='현재 실행 가능한 보조 기능 없음' for x in app.subheader)
    assert any('누락된 것이 아닙니다' in x.value for x in app.caption)
    assert not any('실행 기능을 자동으로 연결했습니다' in x.value for x in app.markdown)
    assert not any(b.label=='이 업무 실행' for b in app.button)


def test_lab_is_separate_and_back_restores_normal_page(system,monkeypatch):
    repo,_,_=system;complete_company(repo,'fixture');app=app_for(repo,monkeypatch)
    app.radio(key='company_workspace_page').set_value('업무 비교').run()
    app.button(key='open_education_lab').click().run()
    assert not app.exception and not app.error
    assert app.radio(key='company_workspace_page').value is None
    assert any(x.value=='교육 공지 실험실' for x in app.title)
    assert any('저장된 교육 업무 정의' in x.value for x in app.info)
    app.button(key='close_education_lab').click().run()
    assert not app.exception and app.radio(key='company_workspace_page').value=='업무 비교'
    app.button(key='open_education_lab').click().run()
    app.radio(key='company_workspace_page').set_value('전환 현황').run()
    assert not app.exception and any(x.value=='전환 현황' for x in app.title)


def test_actions_and_downloads_are_in_their_own_pages(system,monkeypatch):
    repo,_,_=system;complete_company(repo,'fixture');app=app_for(repo,monkeypatch)
    for page in ['전환 현황','자동화 평가','업무 실행','업무 비교','기업 분석 보고서']:
        app.radio(key='company_workspace_page').set_value(page).run()
        assert not app.exception
        assert any(b.label=='전체 분석 실행' for b in app.button)==(page=='전환 현황')
        labels=[x.label for x in app.get('download_button')]
        assert ('보고서 내려받기' in labels)==(page=='기업 분석 보고서')
        assert ('전체 업무표 내려받기' in labels)==(page=='기업 분석 보고서')



def test_empty_workspace_has_a_clear_message(system,monkeypatch):
    repo,_,_=system;state=repo.legacy('fixture');state['tasks']=[];state['task_groups']=[]
    with repo.db:repo.db.execute('UPDATE runs SET value=? WHERE id=?',(json.dumps(state),'fixture'))
    complete_company(repo,'fixture');app=app_for(repo,monkeypatch)
    app.radio(key='company_workspace_page').set_value('업무 실행').run()
    assert not app.exception and not app.error
    assert any('아직 정의된 업무가 없습니다' in x.value for x in app.info)
