"""Two actions: collect data, or read the automatically defined work."""
from collections import defaultdict
from pathlib import Path
from html import escape
import base64
import hashlib
import streamlit as st
from config import Settings
from knowledge_engine.storage import Store
from knowledge_engine.mvp_jobs import start_collection,read_job
from frontend.task_table import clean_text,standard_rows,table_html
from knowledge_engine.standard_profiles import task_signature
from frontend.education_ui import render_education
from frontend.workspace_navigation import PAGES,open_task,open_lab,close_lab,leave_lab
from knowledge_engine.education_agent import TASK_ID


def display_text(value):
    return clean_text(value)


def department_groups(state):
    departments=defaultdict(list)
    for task in (state or {}).get('tasks',[]):
        departments[task.get('department_name') or '부서 미소속 업무'].append(task)
    return sorted(departments.items(),key=lambda item:(item[0]=='부서 미소속 업무',item[0]))


def section_id(department):
    return 'department-'+hashlib.sha256(department.encode()).hexdigest()[:12]


def render_navigation(groups):
    with st.sidebar:
        st.caption('부서 바로가기')
        for department,tasks in groups:
            st.markdown(f'<a class="side-link" href="#{section_id(department)}" target="_self">└ &nbsp; {escape(display_text(department))}<span class="side-count">{len(tasks)}</span></a>',unsafe_allow_html=True)
        st.markdown('<div class="side-foot">회사의 일을 한곳에.<br>업무를 이해하고, 함께 이어갑니다.</div>',unsafe_allow_html=True)


def render_department_cards(groups):
    count=sum(len(tasks) for _,tasks in groups)
    st.markdown(f'<div class="section-top"><h2>부서별 업무</h2><span>{len(groups)}개 분류 · {count}개 업무</span></div>',unsafe_allow_html=True)
    cards=[]
    for index,(department,tasks) in enumerate(groups):
        cards.append(f'<a class="department-card" href="#{section_id(department)}" target="_self"><span class="department-icon tone-{index%4}">▤</span><span><strong>{escape(display_text(department))}</strong><small>정의된 업무 {len(tasks)}개</small></span><span class="card-arrow">↗</span></a>')
    st.markdown('<div class="department-grid">'+''.join(cards)+'</div>',unsafe_allow_html=True)


def render_tasks(state, store=None):
    tasks=state.get('tasks',[]) if state else []
    if not tasks:
        st.info('아직 정의된 업무가 없습니다. 데이터를 수집하면 업무를 자동으로 정리합니다.')
        return
    st.subheader('정의된 업무')
    st.caption(f'업무 {len(tasks)}개 · 업무명을 클릭하면 상세 내용을 볼 수 있습니다.')
    if state.get('status')!='COMPLETED':st.caption('현재 확보한 자료 기준입니다. 확인되지 않은 내용은 확인 필요로 표시합니다.')
    for department,values in department_groups(state):
        st.markdown(f'<div class="department-section" id="{section_id(department)}"><h3>{escape(display_text(department))}</h3><span class="count-pill">{len(values)}</span></div>',unsafe_allow_html=True)
        for task in sorted(values,key=lambda t:t['task_name']['value']):
            with st.expander(display_text(task['task_name']['value'])):
                st.markdown('<div class="definition-kicker">WORK DEFINITION</div><div class="definition-title">표준 업무 정의서</div>',unsafe_allow_html=True)
                saved=state.get('standard_task_profiles',{}).get(task['task_id'],{})
                profile=saved.get('result',{}) if saved.get('task_signature')==task_signature(task) else {}
                st.markdown(table_html(standard_rows(task,profile)),unsafe_allow_html=True)
                st.caption('이 업무도 같은 평가·실행·비교 화면에서 확인합니다. 실행 범위가 없으면 이유를 표시합니다.')
                columns=st.columns(3)
                for col,label,page in zip(columns,['평가 보기','실행 범위 보기','비교 보기'],['자동화 평가','업무 실행','업무 비교']):
                    with col:st.button(label,key='task_link_'+task['task_id']+'_'+page,on_click=open_task,
                        args=(task['task_id'],task.get('department_name') or '공통 업무',page),width='stretch')


def render():
    st.set_page_config(page_title='회사 업무 · 업무 핸드북',page_icon='📖',layout='wide',initial_sidebar_state='auto')
    directory=Path(__file__).parent
    st.markdown('<style>'+directory.joinpath('design.css').read_text(encoding='utf-8')+'</style>',unsafe_allow_html=True)
    settings=Settings();store=Store(settings);rid=store.latest()
    state=None
    if rid:
        store.run_id=rid;state=store.load_run()
    with st.sidebar:
        st.markdown('<div class="brand"><span class="brand-mark"></span>업무 자동화</div><div class="side-sub">평가 · 실행 · 비교</div>',unsafe_allow_html=True)
        page=st.radio('작업 공간',PAGES,key='company_workspace_page',on_change=leave_lab)
        with st.expander('개별 활동 실험'):
            st.caption('특정 활동을 깊게 시험하는 별도 공간입니다. 일반 업무의 실행 가능 여부는 공통 화면에서 확인하세요.')
            st.button('교육 공지 실험실 열기',key='open_education_lab',on_click=open_lab,width='stretch')
    if st.session_state.get('education_lab_open'):
        st.title('교육 공지 실험실')
        st.caption('교육 운영 중 회차별 실습 준비·공지 활동만 다루는 전용 실험입니다. 일반 업무 평가·실행과 별도로 기록합니다.')
        st.button('기본 업무 화면으로 돌아가기',on_click=close_lab,key='close_education_lab')
        task=next((t for t in (state or {}).get('tasks',[]) if t['task_id']==TASK_ID),None)
        if task:render_education(task,store)
        else:st.info('저장된 교육 업무 정의가 있어야 이 실험을 사용할 수 있습니다. 공통 작업 공간은 계속 이용할 수 있습니다.')
        store.db.close();return
    page=page or '업무 핸드북'
    if page!='업무 핸드북':
        store.db.close()
        from frontend.automation_workspace import render as render_automation
        render_automation(settings,rid,page)
        return
    groups=department_groups(state)
    render_navigation(groups)
    st.markdown('<div id="company-home" class="breadcrumb">워크스페이스 <span> / &nbsp; 회사 업무</span></div>',unsafe_allow_html=True)
    illustration=base64.b64encode(directory.joinpath('assets/handbook.svg').read_bytes()).decode()
    st.markdown(f'<div class="cover"><span class="cover-note">A PLACE FOR THE WAY WE WORK</span><img src="data:image/svg+xml;base64,{illustration}" alt="펼쳐진 업무 핸드북과 자라나는 새싹의 손그림" /></div><span class="eyebrow">우리 회사의 일하는 방식</span>',unsafe_allow_html=True)
    st.title('회사 업무')
    st.markdown('<p class="intro">흩어진 자료에서 발견한 일들을, 하나의 핸드북으로.<br>부서별 업무와 수행 과정을 차분히 살펴보세요.</p>',unsafe_allow_html=True)
    job=read_job(settings)
    left,right=st.columns(2)
    with left:
        collect=st.button('데이터 수집',type='primary',width='stretch',disabled=job.get('status')=='RUNNING')
    with right:
        results=st.button('정의된 업무 보기',width='stretch')
    if collect:
        job=start_collection(settings,rid);st.rerun()
    if results:st.session_state['show_tasks']=True
    if job.get('status')=='RUNNING':
        @st.fragment(run_every='3s')
        def progress():
            current=read_job(settings)
            if current.get('status')!='RUNNING':st.rerun()
            st.info('자료를 수집하고 업무를 자동으로 정리하고 있습니다. 저장된 업무는 아래에서 확인할 수 있습니다.')
        progress()
    elif job.get('status') in ('PAUSED','FAILED','INTERRUPTED'):
        st.caption('일부 작업이 보류됐습니다. 저장된 업무는 계속 확인할 수 있습니다.')
    elif job.get('status')=='DONE':
        st.caption('자료 수집과 업무 정리가 끝났습니다.')
        if st.session_state.get('completed_job')!=job.get('finished_at'):
            st.session_state['show_tasks']=True;st.session_state['completed_job']=job.get('finished_at')
    st.divider()
    if groups:
        render_department_cards(groups)
        render_tasks(state,store)
    else:st.caption('데이터를 수집하면 업무를 자동으로 정리합니다.')
    st.markdown('<div class="page-foot">회사 업무 핸드북 &nbsp;·&nbsp; 현재 저장된 자료를 바탕으로 정리한 업무입니다.</div>',unsafe_allow_html=True)
    store.db.close()
