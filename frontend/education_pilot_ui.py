"""Guided real observations; no generated human measurements or automatic accuracy claims."""
from datetime import datetime,timezone
import json
import sqlite3
import streamlit as st
from knowledge_engine.education_pilot import create_pilot,list_pilots,update_pilot,RUBRIC,STAGES,SCOPE
from knowledge_engine.education_agent import execution_label,measurements
from knowledge_engine.education_reporting import comparison
from frontend.education_reporting_ui import show_comparison


def act(store,pilot,action,**kwargs):
    try:
        update_pilot(store,pilot['pilot_id'],pilot['version'],action,**kwargs)
        st.rerun()
    except ValueError as exc:st.error(str(exc))
    except sqlite3.Error:st.error('실험 기록 저장 실패. 상태를 다시 확인하세요.')


def render_pilot(store,runs):
    st.caption('단계 6 · 같은 자료로 수동 공지를 작성하고 자동화 결과를 검토·수정한 뒤 비교합니다. 예시 수치를 넣지 않습니다.')
    eligible=[r for r in runs if r['status']=='READY' and not r.get('reused_post') and not r['demo']]
    with st.expander('새 실제 비교 실험 만들기'):
        if eligible:
            chosen=st.selectbox('실험 기준이 될 신규 게시 실행',eligible,format_func=execution_label,key='pilot_execution')
            participant=st.text_input('수행자 구분 이름(닉네임 가능)',key='pilot_participant')
            prior=st.checkbox('이 회차의 자동화 공지를 이미 본 적이 있습니다',key='pilot_prior_viewed')
            if st.button('실제 비교 실험 만들기',key='pilot_create'):
                try:
                    created=create_pilot(store,chosen['execution_id'],participant,prior_viewed=prior)
                    st.session_state['pilot_choice']=created['pilot_id'];st.rerun()
                except ValueError as exc:st.error(str(exc))
                except sqlite3.Error:st.error('실험을 만들지 못했습니다.')
        else:st.info('저장 자료 기반의 신규 게시 READY 실행이 필요합니다. 합성 입력·보류·재사용 실행은 제외합니다.')
    pilots=list_pilots(store)
    if not pilots:
        st.info('아직 실제 비교 실험이 없습니다. 위에서 수행자를 입력해 실험을 만드세요.');return
    by_id={p['pilot_id']:p for p in pilots}
    identity=st.selectbox('진행할 비교 실험',list(by_id),format_func=lambda key:
        by_id[key]['participant']+' · '+STAGES[by_id[key]['stage']]+' · '+key[:8],key='pilot_choice')
    pilot=by_id[identity];stage=pilot['stage'];prefix='pilot_'+identity
    st.write('진행 상태: '+STAGES[stage]);st.caption(SCOPE)
    st.caption('버튼 구간의 서버 경과시간을 측정합니다. 휴식·다른 업무를 할 때 일시정지하고, 저장 전 실제 작업 구간인지 직접 확인하세요. 수행자 이름은 본인 확인 수단이 아닙니다.')
    if pilot['input_snapshot'].get('team_schedule'):
        st.info('팀 설정 교육시간을 포함한 입력입니다. 사람의 실제 관측을 남길 수 있지만 공식 회사 운영 효과로 일반화하지 않습니다.')
    if pilot['prior_viewed_automated_notice']:st.caption('자동화 공지 사전 열람 이력이 있습니다. 학습 효과가 있을 수 있습니다.')
    if stage=='MANUAL_READY':
        st.write('수동 작성 시작을 누른 뒤 공통 자료가 표시됩니다. 자료 읽기·공지 작성·자체 검수 시간을 함께 측정하세요.')
        if st.button('수동 작성 시작',key=prefix+'_manual_start'):act(store,pilot,'manual_start')
        return
    with st.expander('이 실험의 고정된 공통 입력·근거',expanded=stage.startswith('MANUAL_')):
        st.json(pilot['input_snapshot'])
    if stage in ('MANUAL_RUNNING','MANUAL_PAUSED','REVIEW_RUNNING','REVIEW_PAUSED'):
        phase='manual' if stage.startswith('MANUAL_') else 'review';timer=pilot['timers'][phase]
        elapsed=timer['seconds']
        if timer['running_since']:
            elapsed+=max(0,(datetime.now(timezone.utc)-datetime.fromisoformat(timer['running_since'])).total_seconds())
        st.metric('측정 구간 합계(현재 화면 기준)',f'{elapsed:.1f}초')
        if phase=='review':
            st.markdown('**자동화 원래 결과(수정 전)**');st.text(pilot['automated_body'])
        text=st.text_area('수동 공지 작성' if phase=='manual' else '자동화 공지 검토·수정',
            value=pilot['manual_body'] if phase=='manual' else (pilot['reviewed_body'] or pilot['automated_body']),
            height=260,key=prefix+'_'+phase+'_body')
        st.caption('임시저장이나 일시정지 시 작성 내용을 DB에 보존합니다. 저장하지 않은 브라우저 입력은 새로고침하면 잃을 수 있습니다.')
        if st.button('작성 내용 임시저장',key=prefix+'_draft'):act(store,pilot,'save_draft',body=text)
        paused=stage.endswith('PAUSED')
        if st.button('측정 재개' if paused else '측정 일시정지',key=prefix+'_pause_resume'):
            act(store,pilot,'resume' if paused else 'pause',body=text)
        if st.button('수동 작성 완료' if phase=='manual' else '자동화 검토 완료',key=prefix+'_finish'):
            act(store,pilot,'manual_finish' if phase=='manual' else 'review_finish',body=text)
    elif stage=='MANUAL_DONE':
        st.success('수동 공지와 측정 구간을 저장했습니다.')
        with st.expander('수동 작성 결과'):st.text(pilot['manual_body'])
        st.write('자동화 검토 시작을 누르면 원래 공지가 표시됩니다. 읽기·검토·수정 시간을 측정하세요.')
        if st.button('자동화 검토 시작',key=prefix+'_review_start'):act(store,pilot,'review_start')
    elif stage=='CHECKING':
        st.write('양쪽 최종 결과를 같은 기준으로 검수하세요. 자동 판정이나 독립 평가자의 검수가 아닙니다.')
        with st.expander('수동 최종 공지',expanded=True):st.text(pilot['manual_body'])
        with st.expander('자동화 검토·수정 후 최종 공지',expanded=True):st.text(pilot['reviewed_body'])
        with st.form(prefix+'_checks'):
            choices={}
            for side,title in [('manual','수동 결과'),('ai','자동화 검토 후 결과')]:
                st.markdown('**'+title+'**');choices[side]={}
                for key,label in RUBRIC:
                    choices[side][key]=st.selectbox(title+' · '+label,['미확인','충족','미충족'],key=prefix+'_'+side+'_'+key)
            manual_cost=st.text_input('기존 방식 총비용(원, 미측정이면 빈칸)',key=prefix+'_manual_cost')
            ai_cost=st.text_input('자동화 방식 총비용(원, 미측정이면 빈칸)',key=prefix+'_ai_cost')
            note=st.text_input('측정 방법·중단 시간·검수·비용 근거 메모',key=prefix+'_note')
            confirmed=st.checkbox('기록된 구간이 실제 작업 시간이며 양쪽을 같은 입력·산출물 범위로 측정했음을 확인합니다',key=prefix+'_confirmed')
            if st.form_submit_button('실험 결과를 실측 비교에 저장'):
                try:
                    if any(v=='미확인' for side in choices.values() for v in side.values()):raise ValueError('양쪽 8개 항목을 모두 검수하세요')
                    checks={side:{k:v=='충족' for k,v in values.items()} for side,values in choices.items()}
                    costs={k:float(v) for k,v in [('manual_cost_krw',manual_cost),('ai_cost_krw',ai_cost)] if v.strip()}
                    act(store,pilot,'finalize',checks=checks,confirmed=confirmed,note=note,costs=costs)
                except ValueError as exc:st.error(str(exc))
    elif stage=='COMPLETED':
        st.success('수동 작성·자동화 검토·사용자 검수 결과를 기존 실측 비교 기록에 저장했습니다.')
        observed=next((m for m in measurements(store,pilot['execution_id']) if m['measurement_id']==pilot['measurement_id']),None)
        if observed:
            compared=comparison(pilot['execution_snapshot'],observed);show_comparison(compared)
            st.download_button('실제 비교 실험 기록 다운로드',json.dumps({'pilot':pilot,'measurement':observed,'comparison':compared},ensure_ascii=False,indent=2),
                file_name='pilot_'+identity+'.json',mime='application/json',key=prefix+'_download')
        st.caption('실행 기록·비교 및 조직·비용 효과 탭에서 같은 실행과 이 실측 관측을 선택하면 보고서를 저장할 수 있습니다. 예외 처리율은 시험하지 않아 미측정입니다.')
