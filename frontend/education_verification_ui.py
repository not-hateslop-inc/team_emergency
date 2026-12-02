"""Explicit offline robustness checks, separate from human observations."""
import json
import sqlite3
import streamlit as st
from knowledge_engine.education_agent import SESSIONS
from knowledge_engine.education_verification import run_verification,verifications


def render_verification(store):
    st.caption('단계 6 · 현재 저장 자료에 시험 오류를 주입하고 기존 실행 코드의 게시·보류·롤백을 확인합니다. 유료 호출은 없습니다.')
    st.info('실험용 게시판은 메모리 DB입니다. 실제 공지·실행·사람 실측은 만들지 않습니다. 정상 입력이 부족하면 시험하지 않음으로 남깁니다.')
    sid=st.selectbox('예외 검증 대상 회차',SESSIONS,key='verification_session')
    team=st.checkbox('팀 시연시간 10:00~18:00 적용',value=True,key='verification_team')
    if st.button('격리된 예외 대응 검증 실행',key='verification_run'):
        try:
            value=run_verification(store,sid,team_schedule=team)
            st.session_state['verification_choice']=value['verification_id']
        except (ValueError,OSError,sqlite3.Error) as exc:
            st.error('검증 결과를 저장하지 못했습니다: '+type(exc).__name__)
    saved=verifications(store)
    if not saved:st.info('아직 저장된 예외 대응 검증이 없습니다.');return
    by_id={v['verification_id']:v for v in saved}
    identity=st.selectbox('저장된 예외 검증',list(by_id),format_func=lambda key:
        by_id[key]['session_id']+' · '+by_id[key]['finished_at']+' · '+key[:8],key='verification_choice')
    value=by_id[identity];counts=value['counts']
    st.write(f"통과 {counts['PASS']}건 · 실패 {counts['FAIL']}건 · 시험하지 않음 {counts['NOT_RUN']}건")
    if counts['FAIL']:st.error('기대 동작과 다른 사례가 있습니다. 세부 결과를 확인하세요.')
    if counts['NOT_RUN']:st.warning('시험하지 않은 항목은 성공으로 계산하지 않습니다.')
    st.table([{'검증 사례':r['title'],'결과':{'PASS':'통과','FAIL':'실패','NOT_RUN':'시험하지 않음'}[r['status']],
               '기대 상태':r['expected_status'],'실제 상태':r.get('actual_status','미실행'),
               '게시 수':r.get('actual_posts','미실행'),'이유':' · '.join(r['reasons']) or '기대 동작 확인'} for r in value['results']])
    st.caption('사람 예외 처리율·사람 활동 시간: 미측정 · 코드 검증 결과를 실제 수행 비교에 자동 반영하지 않습니다.')
    for limitation in value['limitations']:st.caption(limitation)
    with st.expander('입력 스냅샷·코드 버전·세부 결과'):st.json(value)
    st.download_button('예외 대응 검증 JSON 다운로드',json.dumps(value,ensure_ascii=False,indent=2),
        file_name='education_verification_'+identity+'.json',mime='application/json',key='verification_download')
