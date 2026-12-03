"""Shared task navigation; dedicated experiments stay outside the main workflow."""
import streamlit as st

PAGES=['업무 핸드북','전환 현황','자동화 평가','업무 실행','업무 비교','기업 분석 보고서']
PAGE_HELP={
    '전환 현황':'현재 업무의 전체 현황과 보조 도구 적용 범위를 확인합니다.',
    '자동화 평가':'선택한 업무에서 프로그램이 맡을 범위와 사람이 유지할 책임을 확인합니다.',
    '업무 실행':'선택한 업무의 지원 범위를 확인하고 저장 자료로 보조 작업을 실행합니다.',
    '업무 비교':'같은 처리 범위의 기존 절차와 실제 결과를 비교합니다. 사람 시간 가정은 별도로 켤 수 있습니다.',
    '기업 분석 보고서':'부서별 역할 분담과 전체 결과를 확인하고 보고서·업무표를 내려받습니다.',
}


def open_task(task_id,department,page):
    st.session_state.update(company_workspace_page=page,education_lab_open=False,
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
