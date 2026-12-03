"""Workspace compatibility entrypoint and bounded tool-output display."""
import streamlit as st
from frontend.workspace_navigation import PAGES


def render(settings,workspace,page):
    from frontend.adoption_workspace import render as render_review_flow
    render_review_flow(settings,workspace,page)


def display_output(output):
    if output.get('inventory') is not None:
        st.dataframe([{'자료':r['title'],'분류':r['category'] if r['category'] not in ('UNKNOWN',None) else '분류 검토 대상',
            '분류 근거':'기존 문서 분석' if r['classification_basis']=='existing_document_analysis' else '담당자 분류 필요'} for r in output['inventory']],hide_index=True)
        st.write(f"중복 후보 묶음 {len(output.get('duplicate_candidates',[]))}개 · 분류 검토 자료 {len(output.get('needs_review',[]))}개")
    if output.get('tables') is not None:
        st.dataframe([{'시트':r['tab'],'데이터 행':r['data_rows'],'집계한 열 수':len(r['column_sums'])} for r in output['tables']],hide_index=True)
        labels={'COLUMN_TOTAL_MISMATCH':'열 합계 불일치','EXACT_DUPLICATE_CANDIDATE':'동일 행 중복 후보','MISSING_VALUE':'필수값 누락','MISSING_REQUIRED_COLUMNS':'필수 열 누락',
            'MISSING_RECORD_ID':'기록 식별값 누락','DUPLICATE_RECORD_ID':'같은 식별값 중복','EMPTY_AMOUNT_REVIEW':'금액 빈칸 검토','AMOUNT_FORMAT_REVIEW':'금액 형식 검토'}
        findings=output.get('findings',[]);st.write(f'지정한 검사 규칙에서 검토 항목 {len(findings)}건')
        if findings:st.dataframe([{'시트':r['tab'],'검사 결과':labels.get(r['type'],r['type']),'관련 열':r.get('column',''),
            '기록 합계':r.get('recorded',''),'계산 합계':r.get('computed','')} for r in findings],hide_index=True)
        st.caption('열 합계·중복·빈칸·형식 검사입니다. 승인액 등의 빈칸은 정상적인 처리 대기일 수 있습니다. 회계 적정성 인증과 지급·정산 확정을 뜻하지 않습니다.')
    if output.get('events') is not None:
        st.write(f"저장된 기간의 일정 {output['event_count']}건")
        st.dataframe([{'일정':r['summary'],'시작':r['start'],'종료':r['end']} for r in output['events']],hide_index=True)
    if output.get('records') is not None:
        if output.get('draft'):st.markdown(output['draft'])
        st.write(f"원문과 대조한 기록 {output['record_count']}개")
        st.dataframe([{'자료':r['source_title'],'기록 내용':r['quote'],'기록상 상태':r['completion_status']} for r in output['records']],hide_index=True)
        if output.get('theme_counts'):
            st.dataframe([{'주제':k,'근거 구절':v} for k,v in output['theme_counts'].items()],hide_index=True);st.caption(output['count_basis'])
    if output.get('files') is not None:
        st.write(f"저장 파일 {output['file_count']}개 · 비밀정보 의심 위치 {output['finding_count']}개")
        st.dataframe([{'파일':r['title'],'저장된 줄 수':r['lines']} for r in output['files']],hide_index=True)
        if output.get('findings'):st.dataframe([{'원문 위치':r['location'],'해당 구간의 줄':r['line_in_segment'],'점검 내용':r['message']} for r in output['findings']],hide_index=True)
        st.caption(output['scope'])
