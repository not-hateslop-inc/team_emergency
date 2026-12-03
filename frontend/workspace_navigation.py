"""Shared task navigation; dedicated experiments stay outside the main workflow."""
import streamlit as st

PAGES=['업무 핸드북','업무별 진행','기업 분석 보고서']
STAGES=['사람 수행 예시','자동화 평가','시험 실행','비교·보고서']
PAGE_HELP={'업무별 진행':'사람 수행 조건을 먼저 선택하고 평가·선택 후 시험합니다.',
    '기업 분석 보고서':'검토한 가정과 실제 시험 결과를 구분해서 보고서를 확인합니다.'}


def open_task(task_id,department,page):
    stage={'자동화 평가':'사람 수행 예시','업무 실행':'시험 실행','업무 비교':'비교·보고서'}.get(page,'사람 수행 예시')
    st.session_state.update(company_workspace_page='업무별 진행',adoption_stage=stage,education_lab_open=False,
        workspace_task_id=task_id,workspace_department=department,
        _selected_work_task=task_id,_selected_work_department=department)


def leave_lab():st.session_state['education_lab_open']=False


def open_lab():
    st.session_state['_lab_return_page']=st.session_state.get('company_workspace_page') or '업무 핸드북'
    st.session_state.update(education_lab_open=True,company_workspace_page=None)


def close_lab():
    st.session_state.update(education_lab_open=False,
        company_workspace_page=st.session_state.get('_lab_return_page','업무 핸드북'))


def task_picker(assessments):
    departments=['전체']+sorted({a['payload']['department'] for a in assessments})
    department=st.session_state.get('workspace_department',st.session_state.get('_selected_work_department','전체'))
    if department not in departments:department='전체'
    st.session_state['workspace_department']=department
    left,right=st.columns([1,3])
    with left:department=st.selectbox('부서',departments,key='workspace_department')
    options=[a for a in assessments if department=='전체' or a['payload']['department']==department]
    by_id={a['payload']['task_id']:a for a in options}
    chosen=st.session_state.get('workspace_task_id',st.session_state.get('_selected_work_task'))
    if chosen not in by_id:chosen=next(iter(by_id))
    st.session_state['workspace_task_id']=chosen
    with right:chosen=st.selectbox('살펴볼 업무',list(by_id),format_func=lambda k:by_id[k]['payload']['task_name'],key='workspace_task_id')
    st.session_state['_selected_work_task']=chosen;st.session_state['_selected_work_department']=department
    return by_id[chosen],options
