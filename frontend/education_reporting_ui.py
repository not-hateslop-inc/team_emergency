"""Measured comparisons and explicitly conditional capacity estimates."""
import json
import sqlite3
import streamlit as st
from knowledge_engine.education_outcomes import task_cost_summary,report_html,outcome_summary,display_number
from knowledge_engine.education_agent import save_measurement, measurements, execution_label
from knowledge_engine.education_reporting import (
    redesign_plan, workflow_status, comparison, projection, save_report, saved_reports,
)

# Keep all measured units visible so runtime is never confused with human activity.
MEASUREMENT_FIELDS=[
    ('manual_seconds','기존 방식의 사람 활동 시간(초)'),
    ('ai_human_seconds','AI 방식의 사람 활동 시간(검토·수정 포함, 초)'),
    ('manual_cost_krw','기존 방식 총비용(인건비·운영비 포함, 원)'),
    ('ai_cost_krw','AI 방식 총비용(인건비·API·운영비 포함, 원)'),
    ('manual_reviewed_items','기존 방식 검토 항목 수'),('manual_correct_items','기존 방식 정확한 항목 수'),
    ('reviewed_items','AI 방식 검토 항목 수'),('correct_items','AI 방식 정확한 항목 수'),
    ('manual_exception_cases','기존 방식 예외 전체 건수'),('manual_handled_exceptions','기존 방식 예외 처리 성공 건수'),
    ('ai_exception_cases','AI 방식 예외 전체 건수'),('ai_handled_exceptions','AI 방식 예외 처리 성공 건수'),
]


def number(value,unit=''):
    return display_number(value,unit)


def comparison_rows(compared):
    m=compared['metrics']
    return [
        {'비교 항목':'사람 활동 시간','기존 방식':number(m['manual_seconds'],'초'),'AI 방식':number(m['ai_human_seconds'],'초'),'차이':number(m['human_seconds_saved'],'초 절감')},
        {'비교 항목':'총비용 (같은 범위의 원화 실측)','기존 방식':number(m['manual_cost_krw'],'원'),'AI 방식':number(m['ai_cost_krw'],'원'),'차이':number(m['cost_saved_krw'],'원 절감')},
        {'비교 항목':'검토 항목 정확률','기존 방식':number(m['manual_rate_percent'],'%'),'AI 방식':number(m['ai_rate_percent'],'%'),'차이':number(m['accuracy_delta_pp'],'%p (AI-기존)')},
        {'비교 항목':'예외 처리 성공률','기존 방식':number(m['manual_exception_rate_percent'],'%'),'AI 방식':number(m['ai_exception_rate_percent'],'%'),'차이':number(m['exception_delta_pp'],'%p (AI-기존)')},
    ]


def show_comparison(compared):
    if compared['demo']:st.warning('합성 입력 또는 팀 시연시간을 사용한 비교입니다. 실제 관측 여부는 아래 관측 근거를 확인하세요. 회사 전체 절감 효과로 일반화하지 않습니다.')
    if compared.get('outcome_summary'):show_outcome(compared['outcome_summary'])
    for reason in compared['reasons']:st.info(reason)
    st.table(comparison_rows(compared))
    if compared.get('generation_api') is not None:
        st.caption('연결된 모델 초안 생성 추정 비용: '+number(compared['generation_api'].get('cost_usd'),' USD')+' · 게시 단계 비용과 별도이며 초안 ID로 중복 제거해야 합니다.')
    st.caption('관측 1건씩 비교하며 서로 다른 실측 기록을 합치지 않습니다. 음수 절감은 시간·비용 증가입니다. 정확률과 예외 처리율은 분모 0이면 미측정입니다.')
    st.caption('프로그램 실행 시간: '+number(compared['program_elapsed_seconds'],'초')+' · 사람 활동 시간과 별도입니다. 원화 총비용에 API 달러 비용을 다시 더하지 않습니다.')


def render_measurements(store,record,saved):
    st.json(record)
    if saved:
        observed=st.selectbox('비교할 실측 관측',saved,format_func=lambda m:m['recorded_at']+' · '+m['note'],
                              key='edu_observation_'+record['execution_id'])
    else:observed=None
    compared=comparison(record,observed)
    show_comparison(compared)
    st.download_button('실행·실측 기록 JSON 다운로드',json.dumps({'execution':record,'measurements':saved,'comparison':compared},ensure_ascii=False,indent=2),
                       file_name='education_'+record['execution_id']+'.json',mime='application/json')
    with st.form('edu_measurements_'+record['execution_id']):
        st.caption('직접 측정한 값만 입력하세요. 빈칸은 미측정입니다. 같은 회차·동일 자료·공지 작성부터 검수까지 같은 업무 범위를 비교하세요.')
        fields={key:st.text_input(label,key='measure_'+key+'_'+record['execution_id']) for key,label in MEASUREMENT_FIELDS}
        scope=st.text_input('비교 범위·입력 자료·검수 기준',key='measure_scope_'+record['execution_id'])
        same=st.checkbox('기존 방식과 AI 방식을 동일 입력·산출물·검수 기준으로 측정했습니다',key='measure_same_scope_'+record['execution_id'])
        note=st.text_input('측정 방법·사람 개입 내용·측정자 메모',key='measure_note_'+record['execution_id'])
        if st.form_submit_button('실측 기록 저장'):
            try:
                values={k:float(v) for k,v in fields.items() if v.strip()}
                save_measurement(store,record['execution_id'],values,note,scope=scope,same_scope_confirmed=same)
                st.rerun()
            except ValueError as exc:st.error(str(exc))
            except sqlite3.Error:st.error('실측 기록을 저장하지 못했습니다. 저장 권한을 확인하세요.')


def render_progress(packet,runs):
    st.table(workflow_status(packet,runs))
    st.markdown('**3단계 · 교육 준비·공지 업무 재설계 제안**')
    st.table(redesign_plan())
    st.caption('이 업무 1건의 역할·검증 흐름 제안입니다. 다른 부서 업무를 분석·통합 완료한 결과가 아니며, 팀의 운영 합의가 필요합니다.')


def render_effects(store,runs):
    st.caption('7단계 · 동일 범위 실측 1건에 연간 업무량을 가정해 계산합니다. 실제 조직 인원 감축 수는 확인 필요로 유지합니다.')
    reports=saved_reports(store)
    if runs:
        record=st.selectbox('효과를 산출할 실행',runs,format_func=execution_label,key='effect_execution')
        observed=measurements(store,record['execution_id'])
        if observed:
            observation=st.selectbox('효과 산출의 실측 근거',observed,format_func=lambda m:m['recorded_at']+' · '+m['note'],key='effect_observation_'+record['execution_id'])
            compared=comparison(record,observation)
            show_comparison(compared)
            annual=st.number_input('연간 업무 횟수 가정(회/년)',min_value=1,value=None,step=1,key='effect_annual_runs')
            hours=st.number_input('1인 연간 가용 근무시간 가정(시간/년)',min_value=0.01,value=None,step=1.0,key='effect_annual_hours')
            estimated=projection(compared,annual,hours)
            st.table([
                {'조건부 산출 항목':label,'결과':number(estimated[key],unit)}
                for key,label,unit in [
                    ('manual_annual_hours','기존 방식의 연간 사람 업무시간','시간/년'),
                    ('residual_annual_hours','AI 방식의 연간 잔존 사람 업무시간','시간/년'),
                    ('annual_hours_saved','연간 사람 업무시간 차이(기존-AI)','시간/년'),
                    ('annual_cost_saved_krw','연간 총비용 차이(기존-AI)','원/년'),
                    ('manual_workload_fte','기존 방식의 업무량 환산 인력',' FTE'),
                    ('residual_workload_fte','잔존 업무량 환산 인력',' FTE'),
                    ('workload_fte_difference','업무량 환산 인력 차이',' FTE')]])
            st.write('실제 감축 인원: 확인 필요')
            for limitation in estimated['limitations']:st.caption(limitation)
            st.markdown('**사람에게 남는 업무**')
            for work in estimated['residual_work']:st.write('• '+work)
            if st.button('비교·재설계 보고서 저장',key='effect_save_report'):
                try:
                    save_report(store,record['execution_id'],observation['measurement_id'],annual,hours)
                    st.success('비교·재설계 보고서 저장 완료')
                    reports=saved_reports(store)
                except ValueError as exc:st.error(str(exc))
                except sqlite3.Error:st.error('보고서를 저장하지 못했습니다.')
        else:st.info('선택한 실행의 실측 기록이 없습니다. 실행 기록·비교 탭에서 먼저 기록하세요.')
    else:st.info('시험 실행 후 실측 기록을 입력하면 조건부 효과를 계산할 수 있습니다.')
    if reports:
        st.markdown('**저장된 비교·재설계 보고서**')
        report=st.selectbox('저장 보고서',reports,format_func=lambda r:
            ('시연용 · ' if r['demo'] else '실제 · ')+r['created_at']+' · '+r['report_id'][:8],key='effect_saved_report')
        summary=report.get('outcome_summary') or outcome_summary(report['execution_snapshot'],report['measurement_snapshot'],report['comparison'])
        show_outcome(summary)
        with st.expander('저장 보고서의 입력·실측·가정·계산 근거'):st.json(report)
        st.download_button('읽기 쉬운 HTML 보고서 다운로드',report_html(report),
                           file_name='education_report_'+report['report_id']+'.html',mime='text/html',key='effect_report_html')
        st.download_button('비교·재설계 보고서 다운로드',json.dumps(report,ensure_ascii=False,indent=2),
                           file_name='education_report_'+report['report_id']+'.json',mime='application/json')


def show_outcome(summary):
    st.markdown('**이번 관측 요약 · '+summary['label']+'**')
    st.caption('입력 근거: '+summary['input_basis']+' · 관측 근거: '+summary['observation_basis'])
    for finding in summary['findings']:st.warning(finding)
    if summary['next_actions']:
        with st.expander('다음에 확인할 항목',expanded=True):
            for action in summary['next_actions']:st.write('• '+action)
    with st.expander('판단 범위와 한계'):
        for limitation in summary['limitations']:st.write('• '+limitation)
    st.caption('도입 결정·실제 감축 인원: 확인 필요')


def render_task_api_cost(store):
    value=task_cost_summary(store)
    with st.expander('교육 자동화 API 비용 원장(수집·업무 정의 비용 제외)'):
        st.table([{'항목':label,'값':display} for label,display in [
            ('기록된 모델 요청 수',str(value['requests'])),
            ('알려진 추정 비용 소계',number(value['known_cost_usd'],' USD')),
            ('미확정 요청 수',str(value['unknown_requests'])),
            ('초안 생성 전체 추정 비용',number(value['total_cost_usd'],' USD')),
            ('예약액 합계(청구액 아님)',number(value['reserved_cost_usd'],' USD')),
            ('게시 단계 알려진 비용',number(value['publication']['known_cost_usd'],' USD')),
            ('게시 단계 미확정 실행',str(value['publication']['unknown_executions'])),
            ('생성·게시 알려진 소계',number(value['combined']['known_cost_usd'],' USD')),
            ('생성·게시 전체 추정 비용',number(value['combined']['total_cost_usd'],' USD'))]])
        st.caption(value['scope']+' · '+value['source'])
        if value['combined']['unknown_items']:st.warning('미확정 요청이 있어 전체 비용을 확정하지 않습니다. 알려진 소계와 예약액만 표시합니다.')
        st.caption('원화 인건비·운영비와 달러 API 추정 비용은 자동 환산·합산하지 않습니다.')
        with st.expander('요청 단위 사용량 근거'):st.json(value)
