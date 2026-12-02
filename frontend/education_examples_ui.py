"""Comparison fixtures and a short protocol for the first actual paired observation."""
import json
import sqlite3
import streamlit as st
from knowledge_engine.education_examples import load_examples,seed_examples,example_report,DISCLAIMER
from frontend.education_reporting_ui import show_comparison,number


def render_examples(store):
    st.warning('합성 예시 · 실제 사람의 수행 시간·비용·검수 결과가 아닙니다.')
    st.caption(DISCLAIMER+' 원래 실행·실측·보고서 테이블과 별도로 저장합니다.')
    if st.button('비교 예시 4개 불러오기',key='edu_seed_examples'):
        try:
            seed_examples(store)
            st.success('합성 예시 4개 준비 완료 · 재실행해도 중복되지 않습니다.')
        except sqlite3.Error:st.error('예시를 저장하지 못했습니다.')
    examples=load_examples(store)
    if not examples:
        st.info('위 버튼을 누르면 네 가지 비교 사례를 확인할 수 있습니다.')
        render_protocol();return
    reports=[example_report(example) for example in examples]
    st.table([{'합성 사례':example['title'],
        '사람 방식':number(example['values']['manual_seconds']/60,'분'),
        'AI 방식의 사람 개입':number(example['values'].get('ai_human_seconds')/60,'분'),
        '시간 차이':number(report['comparison']['metrics']['human_seconds_saved']/60,'분 절감'),
        '비용 차이':number(report['comparison']['metrics']['cost_saved_krw'],'원 절감'),
        '정확률 차이':number(report['comparison']['metrics']['accuracy_delta_pp'],'%p')}
        for example,report in zip(examples,reports)])
    example=st.selectbox('살펴볼 합성 사례',examples,format_func=lambda value:value['title'],key='edu_example_case')
    st.write(example['description'])
    report=example_report(example)
    show_comparison(report['comparison'])
    for note in report['interpretation']:st.write('• '+note)
    with st.expander('합성 입력값과 검수 건수'):
        st.json({'kind':'synthetic_example','disclaimer':DISCLAIMER,'values':example['values']})
    st.caption('연간 가정을 비워 두면 효과를 추정하지 않습니다. 입력한 경우에도 합성 시나리오의 산술 예시입니다.')
    annual=st.number_input('예시의 연간 업무 횟수 가정',min_value=1,value=None,step=1,key='example_annual_runs')
    hours=st.number_input('예시의 1인 연간 가용 근무시간 가정',min_value=.01,value=None,step=1.0,key='example_annual_hours')
    report=example_report(example,annual,hours)
    st.table([{'조건부 예시 산출':label,'결과':number(report['projection'][key],unit)}
        for key,label,unit in [('annual_hours_saved','연간 사람 업무시간 차이','시간/년'),
            ('annual_cost_saved_krw','연간 총비용 차이','원/년'),
            ('residual_annual_hours','연간 잔존 사람 업무시간','시간/년'),
            ('workload_fte_difference','업무량 환산 인력 차이',' FTE')]])
    st.caption('실제 감축 인원은 판정하지 않습니다. 네 사례는 독립적인 가상 조건이며 합산·평균하지 않습니다.')
    st.download_button('합성 예시 보고서 다운로드',json.dumps(report,ensure_ascii=False,indent=2),
        file_name='SYNTHETIC_'+example['id']+'.json',mime='application/json',key='edu_example_download')
    render_protocol()


def render_protocol():
    with st.expander('실제 측정은 이렇게 진행하세요'):
        st.write('1. 처음 신규 게시한 READY 실행을 고르고, 그 실행의 입력 스냅샷을 공통 자료로 고정합니다. 기존 공지 재사용 실행은 제외합니다.')
        st.write('2. 수동 방식: 공통 자료를 읽기 시작할 때부터 공지 작성·자체 검수 완료까지의 사람 활동 시간을 재세요. 휴식·다른 업무 시간은 따로 기록합니다.')
        st.write('3. 자동화 방식: 결과를 검토하고 수정하는 데 들어간 사람 활동 시간을 재세요. 프로그램 경과 시간은 별도로 기록된 값을 사용합니다.')
        st.write('4. 같은 기준으로 양쪽 결과를 검수합니다: 회차, 날짜, 팀 설정 시간 표시, 준비물, 실습 경로·링크, 제출 방법, 근거 링크, 다른 회차 혼입 여부.')
        st.write('5. 비용은 동일 범위의 인건비·API·운영비를 포함해 산정하고 산정 방법을 메모합니다. 확인하지 못한 항목과 예외 처리 결과는 비워 두세요.')
        st.write('6. 실행 기록·비교 탭에 실제 측정값과 비교 범위를 입력하세요. 한 사람이 두 방식을 연속 수행하면 학습 효과가 있으므로 수행 순서·참가자·측정일도 메모하세요.')
        st.caption('팀 설정 10:00~18:00은 교육 일정이며 처리 시간 측정값이 아닙니다. 이 절차는 사용자 측정을 돕는 안내이며 활동을 자동 감시·측정하지 않습니다.')
