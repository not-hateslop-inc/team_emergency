"""Opt-in fictional human times, separated from real operating comparisons."""
import json
import streamlit as st
from knowledge_engine.benchmarking.illustrative import PRESETS,illustrative_comparison


def render_illustration(assessment,comparison):
    targets=[t for t in assessment['prototype_targets'] if t['capability'] in PRESETS]
    if not targets:return
    prefix='assumed_time_'+assessment['task_id']
    with st.expander('설명용 사람 시간 예시 — 실측 아님'):
        st.caption('사람 시간은 Codex가 설명을 위해 정한 가상값입니다. 실제 수행 기록·회사 성과·업계 평균이 아닙니다.')
        if not st.checkbox('설명용 가정으로 비교해 보기',key=prefix+'_enabled'):return
        labels={t['capability']:t['label'] for t in targets}
        capability=st.selectbox('예시로 비교할 보조 작업',list(labels),format_func=labels.get,key=prefix+'_capability')
        preset=PRESETS[capability];key=prefix+'_'+capability
        st.caption('범위: 선택한 보조 작업의 같은 입력 자료. 전체 업무의 현장 수행·승인 시간은 제외합니다.')
        with st.form(key+'_form'):
            left,right=st.columns(2)
            with left:
                st.markdown('**수동 방식 · 사람 시간 가정**')
                manual=[st.number_input(label,min_value=0.0,value=float(value),step=1.0,key=key+'_manual_'+str(i)) for i,(label,value) in enumerate(zip(
                    ['수동 · 자료 확인(분)','수동 · 지정 항목 처리·점검(분)','수동 · 결과 정리·자체 검수(분)'],preset['manual']))]
            with right:
                st.markdown('**보조 도구 사용 · 사람 시간 가정**')
                assisted=[st.number_input(label,min_value=0.0,value=float(value),step=1.0,key=key+'_assisted_'+str(i)) for i,(label,value) in enumerate(zip(
                    ['보조 도구 · 입력 준비·결과 확인 준비(분)','보조 도구 · 결과 검수·수정(분)'],preset['assisted']))]
            st.form_submit_button('가정값으로 다시 계산')
        try:value=illustrative_comparison(assessment,comparison,capability,manual,assisted)
        except ValueError as exc:st.error(str(exc));return
        st.table([{'비교 항목':'사람 활동시간(모두 가정)','수동 방식':f"{value['manual_human_seconds']/60:g}분",'보조 도구 사용':f"{value['assisted_human_seconds']/60:g}분"},
            {'비교 항목':'저장된 프로그램 실행시간(별도 계측)','수동 방식':'해당 없음','보조 도구 사용':
             f"{value['recorded_tool_seconds']:.2f}초" if value['recorded_tool_seconds'] is not None else '미측정'}])
        st.write(f"가정에 따른 사람 개입시간 차이: {value['assumed_human_seconds_difference']/60:g}분 (수동 − 보조 도구 사용)")
        st.warning('가정에 따른 계산이며 실제 절감 효과가 아닙니다. 품질·비용·필요 인력은 이 예시로 확정하지 않습니다.')
        st.caption(value['tool_time_basis'])
        st.caption('이 예시는 실측 DB와 기업 분석 보고서에 저장·합산되지 않습니다. 가정 표시가 있는 JSON만 별도로 내려받습니다.')
        st.download_button('가정 시간 비교 예시 다운로드',json.dumps(value,ensure_ascii=False,indent=2),
            file_name='simulated_human_time_'+assessment['task_id']+'_'+capability+'.json',mime='application/json',key=key+'_download')
