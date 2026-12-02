"""Optional existing-model draft generation; no network request on page render."""
import json
import sqlite3
import streamlit as st
from knowledge_engine.education_agent import SESSIONS
from knowledge_engine.education_llm import generate_draft,list_drafts,publish_draft,reject_draft
from knowledge_engine.providers import BudgetStop,ProcessingDenied
from knowledge_engine.run_lock import RunBusy
from frontend.education_reporting_ui import number


def render_llm(store):
    st.caption('기존 모델로 공지 문장을 작성합니다. 회차·날짜·시각·준비물·제출 지침은 검증된 입력값으로 고정합니다. 모델 문장은 검토 후에만 로컬 게시할 수 있습니다.')
    session=st.selectbox('모델 초안 대상 회차',SESSIONS,key='llm_session')
    team=st.checkbox('팀 시연시간 10:00~18:00 적용',value=True,key='llm_team_time')
    st.caption('아래 생성 버튼은 실제 API를 호출할 수 있습니다. 기존 모델·외부 처리 설정·캐시·남은 예산을 그대로 사용합니다. 화면 열람과 저장된 초안 보기는 API를 호출하지 않습니다.')
    if st.button('기존 모델로 공지 초안 생성 (유료 호출 가능)',key='llm_generate'):
        try:
            value=generate_draft(store,session,team_schedule=team,allow_api=True)
            st.session_state['llm_selected']=value['draft_id']
            if value.get('cache_reused'):st.info('같은 입력·모델의 저장된 초안을 재사용했습니다. 새 모델 요청은 하지 않았습니다.')
        except RunBusy:st.warning('같은 Run의 다른 작업이 실행 중입니다. 완료 후 다시 진행하세요.')
        except (BudgetStop,ProcessingDenied):st.error('기존 예산·동의·키·Run 상태 때문에 모델 실행이 차단됐습니다. 설정을 확인하세요.')
        except (OSError,sqlite3.Error,ValueError,KeyError):st.error('초안 처리 실패. 실행 중인 다른 작업과 저장·시간 설정을 확인하세요.')
    drafts=list_drafts(store)
    if not drafts:
        st.info('저장된 모델 초안이 없습니다. 실제 API 실행은 나중에 진행할 수 있습니다.');return
    by_id={v['draft_id']:v for v in drafts}
    identity=st.selectbox('저장된 모델 초안',list(by_id),format_func=lambda key:
        by_id[key]['session_id']+' · '+by_id[key]['status']+' · '+by_id[key]['created_at'],key='llm_selected')
    draft=by_id[identity]
    for reason in draft['reasons']:st.warning(reason)
    api=draft['api']
    st.write('초안 생성 API 요청: '+str(api.get('calls',0))+'회 · 추정 비용: '+number(api.get('cost_usd'),' USD'))
    if api.get('cost_usd') is None:st.caption('실패·결과 미확인 요청의 비용은 확정하지 않고 예약액을 유지합니다.')
    if draft['body']:
        st.text(draft['body'])
        st.caption('고정된 사실과 별도로 제목·소개·맺음말은 모델이 작성한 문장입니다. 원문에 없는 주장이나 잘못된 안내가 없는지 검토하세요.')
    if draft['status'] in ('REVIEW_REQUIRED','APPROVED','PUBLISHED','PUBLISH_HELD'):
        with st.form('llm_review_'+identity):
            reviewer=st.text_input('초안 검토자 구분 이름',key='llm_reviewer_'+identity)
            feedback=st.text_area('서술 수정 요청(사실·일정 값 변경은 별도 원문/설정 수정 필요)',key='llm_feedback_'+identity)
            confirmed=st.checkbox('모델의 서술과 원문 근거, 팀 시연시간 구분을 검토했습니다',key='llm_confirm_'+identity)
            if st.form_submit_button('검토한 초안을 로컬 게시'):
                try:
                    result=publish_draft(store,identity,reviewer,confirmed=confirmed)
                    draft=next(value for value in list_drafts(store) if value['draft_id']==identity)
                    if result['status']=='READY':st.success('준비 완료 · 검토한 초안의 저장을 확인했습니다.')
                    else:
                        st.warning('게시 보류 · 기존 공지를 덮어쓰지 않았습니다.')
                        for reason in result['reasons']:st.write(reason)
                except (ValueError,OSError,sqlite3.Error):st.error('게시 실패. 검토 확인과 생성 이후 입력 변경 여부를 확인하세요.')
            if st.form_submit_button('초안 반려·수정 요청 저장'):
                try:
                    draft=reject_draft(store,identity,reviewer,feedback)
                    st.info('수정 요청을 저장했습니다. 재작성하려면 생성 버튼을 다시 누르세요. 지금은 모델을 호출하지 않았습니다.')
                except (ValueError,OSError,sqlite3.Error):st.error('반려 가능한 초안인지 확인하고 검토자 이름·수정 요청을 입력하세요.')
    with st.expander('초안 근거·생성 사용량·게시 기록'):
        st.json(draft)
    st.download_button('모델 초안 기록 다운로드',json.dumps(draft,ensure_ascii=False,indent=2),
                       file_name='llm_draft_'+identity+'.json',mime='application/json',key='llm_download')
