"""Education automation panels in the existing task-detail view."""
import sqlite3
import streamlit as st
from frontend.education_verification_ui import render_verification
from frontend.education_llm_ui import render_llm
from frontend.education_pilot_ui import render_pilot
from frontend.education_examples_ui import render_examples
from frontend.education_reporting_ui import render_progress, render_measurements, render_effects, render_task_api_cost
from knowledge_engine.education_agent import (
    TASK_ID, SESSIONS, LABELS, extract_inputs, demo_inputs, assessment, execute,
    history, measurements, apply_team_schedule, execution_label,
)


def render_education(task, store):
    if task['task_id']!=TASK_ID:return
    st.divider()
    st.subheader('회차별 실습 준비 및 참가자 공지')
    st.caption('교육부 담당자의 준비·공지 업무만 실행합니다. 강의 진행·참가자 PR 제출·API 키 배부는 별도 활동입니다.')
    progress,evaluation,trial,llm,board,pilot,logs,effects,examples,verification=st.tabs(['진행 단계·업무 재설계','AI 대체 평가','시험 실행','모델 공지 초안','로컬 시연 게시판','실제 비교 실험','실행 기록·비교','조직·비용 효과','비교 예시','예외 대응 검증'])
    with trial:
        mode=st.radio('입력 자료',['실제 저장 자료','저장 자료 + 팀 시연시간','시연용 합성 데이터'],index=1,key='edu_mode')
        demo=mode=='시연용 합성 데이터'
        sid=st.selectbox('대상 회차',SESSIONS[:1] if demo else SESSIONS,key='edu_session_'+str(demo))
        if demo:st.warning('시연용: 날짜·시각·준비물·제출 지침을 포함한 합성 입력입니다. 회사의 실제 공지가 아닙니다.')
        team_schedule=mode=='저장 자료 + 팀 시연시간'
        packet=demo_inputs() if demo else extract_inputs(store.documents())[sid]
        if team_schedule:
            try:packet=apply_team_schedule(packet,store.s)
            except (ValueError,OSError,KeyError):
                st.error('팀 시연시간 설정을 읽을 수 없습니다. 설정 파일을 확인하세요.');return
            st.info('팀 시연시간 10:00~18:00 (Asia/Seoul)을 사용합니다. 원문에서 확인한 공식 교육 시각이 아닙니다.' if packet.get('team_schedule') else '팀 시연시간 적용 조건에 맞지 않아 원문 일정을 유지합니다. 공식 시각·날짜 충돌은 덮어쓰지 않습니다.')
        st.caption('일정·실습 자료·제출 지침을 로컬 원문에서 조회합니다. 모델 호출·재수집 없이 명시된 표만 추출하며, 서술 해석이 필요한 누락값은 확인 필요로 둡니다.')
        st.table([{'실행 입력':label,'조회값':'\n'.join(dict.fromkeys(x['value']+
            (' ~ '+x.get('end','') if key=='schedule' else '') for x in packet['fields'][key])) or '확인 필요'}
            for key,label in LABELS.items()])
        with st.expander('실행 입력의 원문 근거·회차 확인'):
            st.json(packet)
        if st.button('검증 후 로컬 게시',key='edu_execute',type='primary'):
            try:
                record=execute(store,sid,demo=demo,trigger="streamlit_button",team_schedule=team_schedule)
                st.session_state['edu_last']=record['execution_id']
            except (sqlite3.Error,OSError,ValueError):
                st.error('게시·기록 저장 실패: 준비 완료로 처리하지 않았습니다. 저장 경로와 권한을 확인하세요.')
    with evaluation:
        st.table(assessment(task,packet))
        st.markdown('**업무 정의서의 근거**')
        st.caption('정의서의 인용은 업무 범위의 근거입니다. 특정 회차의 실행값으로 자동 사용하지 않습니다.')
        st.json({'업무명':task.get('task_name'),
                 '자료와 규정':task.get('related_internal_data_and_policies'),
                 '확인 필요':task.get('missing_information',[])})
        st.markdown('**사람에게 남는 일**')
        st.write('공식 교육 시각 확인, 상충·오래된 원문 판단, 변경된 공지 검토, 승인권자·게시 권한 확인, 결과 검수와 실측 기록. 실제 운영 게시판 연결과 자동 승인은 이번 범위 밖입니다.')
    runs,posts=history(store)
    with progress:render_progress(packet,runs)
    with effects:render_effects(store,runs)
    with examples:render_examples(store)
    with pilot:render_pilot(store,runs)
    with llm:render_llm(store)
    with verification:render_verification(store)
    latest=next((r for r in runs if r['execution_id']==st.session_state.get('edu_last')),None)
    if latest and latest["session_id"]==sid and latest["demo"]==demo and bool(latest["input_snapshot"].get("team_schedule"))==bool(packet.get("team_schedule")):
        with trial:
            if latest['status']=='READY':st.success('준비 완료 · 공지 저장 확인'+(' · 기존 공지 재사용' if latest.get('reused_post') else ''))
            elif latest['status']=='FAILED':st.error('저장 실패 · 준비 완료로 처리하지 않았습니다.')
            else:
                st.warning('보류 · 공지를 새로 생성하지 않았습니다.')
                for reason in latest['reasons']:st.write('• '+reason)
            st.caption(f"실행 ID: {latest['execution_id']} · 실행 시간: {latest['elapsed_seconds']}초 · 게시 단계 API 호출 0회"+(' · 초안 생성 사용량은 연결된 초안 기록에서 확인하세요' if latest.get('draft_id') else ' / 이번 로컬 실행 API 비용 $0'))
    with board:
        st.caption('실제 자료와 합성 시연 공지는 구분해 저장합니다. 게시물은 회차당 하나이며, 변경 입력의 재실행은 담당자 검토를 위해 보류합니다.')
        if not posts:st.info('저장된 공지가 없습니다.')
        for post in posts:
            st.markdown('**'+('시연용 합성 데이터 · ' if post['demo'] else '저장 자료 + 팀 시연시간 · ' if post.get('input_snapshot',{}).get('team_schedule') else '실제 자료 · ')+post['session_id']+'**')
            st.caption('준비 완료 · 게시 ID '+post['post_id']+' · '+post['created_at'])
            st.text(post['body'])
    with logs:
        render_task_api_cost(store)
        st.caption('실행 시간은 프로그램 경과 시간입니다. 사람의 선택·클릭은 기록하되 활동 시간은 추정하지 않습니다. 수동 처리·검수·정확도·절감 효과는 측정 전 미측정입니다. $0은 이번 로컬 실행만의 API 비용입니다.')
        if not runs:st.info('아직 실행 기록이 없습니다.');return
        record=st.selectbox('비교할 실행 기록',runs,format_func=execution_label,key='edu_record')
        saved=measurements(store,record['execution_id'])
        render_measurements(store,record,saved)
