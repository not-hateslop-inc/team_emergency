"""Business-user workspaces: saved data in, clear decisions and actual work products out."""
import json
import streamlit as st
from frontend.illustrative_comparison import render_illustration
from knowledge_engine.automation.repository import Repository,signature
from knowledge_engine.automation.operational import (complete_company,current_report,assessment_rows,comparison_rows,
    export_report,policy,company_documents,analysis_version)
from knowledge_engine.automation.workflow import implementation_version

PAGES=['업무 핸드북','전환 현황','자동화 평가','업무 실행','업무 비교','기업 분석 보고서']
MODE_NAMES={'PARTIAL_AUTOMATION':'일부 활동 자동화','HUMAN_ONLY':'사람 수행 유지',
    'HUMAN_AI_HYBRID':'사람과 프로그램 협업','AI_ONLY':'프로그램 단독 수행'}


def produce(repo,workspace,force_task=None):
    progress=st.progress(0,text='선택한 업무를 실행하고 변경 없는 다른 결과는 재사용합니다.' if force_task else '저장된 자료와 업무를 읽고 있습니다.')
    def update(i,n,name):progress.progress(i/max(n,1),text=f'{i}/{n}개 업무 처리 · {name}')
    try:return complete_company(repo,workspace,progress=update,force_task_ids={force_task} if force_task else None)
    finally:progress.empty()


def is_current(repo,workspace,report):
    if not report:return False
    p=report['payload'];state=repo.legacy(workspace)
    if len(state.get('tasks',[]))!=p['task_count'] or p.get('implementation_version')!=implementation_version():return False
    if p.get('policy_hash')!=signature(policy()):return False
    if p.get('analysis_version')!=analysis_version():return False
    task_versions={r['payload']['task_id']:repo.get(r['snapshot_id'])['payload']['task'] for r in assessment_rows(repo,report)}
    if any(task_versions.get(t['task_id'])!=t for t in state.get('tasks',[])):return False
    try:
        for record in assessment_rows(repo,report):repo.require_current(record['snapshot_id'])
    except ValueError:return False
    versions={i:d.get('content_hash') for i,d in company_documents(repo,workspace).items()}
    return versions==p['source_versions']


def result_table(assessments,comparisons):
    return [{'부서':a['payload']['department'],'업무':a['payload']['task_name'],'보수적 점수':a['payload']['score'],
        '업무 전체':a['payload']['decision'],'일부 활동':a['payload']['partial_decision'],
        '최종 방식':MODE_NAMES[comparisons[a['payload']['task_id']]['payload']['final_mode']]} for a in assessments]


def render(settings,workspace,page):
    st.title(page)
    st.markdown('저장된 회사 자료에서 **평가 → 실행 → 비교 → 최종 보고서**를 자동으로 연결합니다.')
    if not workspace:st.info('업무 핸드북에서 회사 자료를 먼저 연결하세요.');return
    repo=Repository(settings)
    try:
        report=current_report(repo,workspace)
        clicked=st.button('전체 분석 실행',type='primary',help='저장된 자료를 사용하며 유효한 실행 결과를 재사용합니다. 새 유료 호출은 발생하지 않습니다.')
        if clicked or not is_current(repo,workspace,report):
            with st.spinner('현재 자료로 업무별 판정과 실제 처리 결과를 만들고 있습니다.'):
                report=produce(repo,workspace)
            st.success('모든 업무의 판정과 최종 수행 방식을 저장했습니다.')
        p=report['payload'];assessments=assessment_rows(repo,report);comparisons={r['payload']['task_id']:r for r in comparison_rows(repo,report)}
        if st.session_state.pop('completed_work_message',False):st.success('실제 처리와 결과 검사를 마쳤습니다.')
        st.caption(f"저장 자료 {p['source_count']}개 중 유효 자료 {p['valid_source_count']}개 · 업무 {p['task_count']}개 · 활동 {p['activity_count']}개")
        if page in ('전환 현황','기업 분석 보고서'):
            if page=='전환 현황':overview(repo,report,assessments,comparisons)
            else:company_report(repo,report,assessments,comparisons)
        else:
            departments=sorted({a['payload']['department'] for a in assessments})
            col1,col2=st.columns([1,3])
            with col1:department=st.selectbox('부서',['전체']+departments)
            options=[a for a in assessments if department=='전체' or a['payload']['department']==department]
            with col2:selected=st.selectbox('살펴볼 업무',options,format_func=lambda a:a['payload']['task_name'])
            comparison=comparisons[selected['payload']['task_id']]
            if page=='자동화 평가':assessment_view(repo,selected,comparison,options)
            elif page=='업무 실행':execution_view(repo,workspace,selected,comparison)
            else:comparison_view(repo,selected,comparison)
        st.divider();left,right=st.columns(2)
        with left:st.download_button('보고서 내려받기',export_report(repo,report,'html'),file_name='기업_AI_전환_분석.html',mime='text/html')
        with right:st.download_button('전체 업무표 내려받기',export_report(repo,report,'csv'),file_name='업무별_전환_결과.csv',mime='text/csv')
    except (ValueError,RuntimeError,PermissionError,OSError,KeyError,TypeError) as exc:
        st.error('처리 도중 문제가 발생했습니다. 기존 결과는 보존되어 있습니다.')
        st.caption(settings.redact(str(exc)))
    finally:repo.close()


def overview(repo,report,assessments,comparisons):
    p=report['payload'];cols=st.columns(4)
    for col,label,value in zip(cols,['판정한 업무','보조 적용 업무','검사를 통과한 실행','사람 수행 유지'],
        [p['task_count'],p['partial_o_tasks'],p['validated_execution_count'],p['modes'].get('HUMAN_ONLY',0)]):col.metric(label,value)
    st.subheader('현재 적용할 업무 구조');st.write(p['recommendation'])
    st.dataframe(result_table(assessments,comparisons),hide_index=True,width='stretch')
    st.caption('전체 X는 현재 도구에 업무 전체를 맡기지 않는다는 확정 판단입니다. 일부 O는 표시된 보조 범위만 실행 대상으로 삼습니다.')


def evidence_view(repo,workspace,source_ids):
    for sid in source_ids:
        row=repo.db.execute('SELECT value FROM sources WHERE run=? AND id=?',(workspace,sid)).fetchone()
        if row:
            doc=json.loads(row[0]);st.markdown(f"- [{doc.get('title') or '제목 없는 자료'}]({doc['url']})")


def assessment_view(repo,assessment,comparison,options):
    a=assessment['payload'];cols=st.columns(3)
    cols[0].metric('업무 전체 수행',a['decision']);cols[1].metric('일부 활동 적용',a['partial_decision']);cols[2].metric('보수적 적합도',f"{a['score']:.0f} / 100")
    st.write(a['reason'])
    st.caption('점수는 현재 자료와 도구에 대한 보수적 운영 적합도입니다. 정확도·시간 절감률·인간 대체율이 아닙니다.')
    st.subheader('프로그램이 맡을 일')
    if a['prototype_targets']:
        for target in a['prototype_targets']:
            with st.container(border=True):
                st.markdown('**'+target['label']+'**');st.write(target['output'])
                st.caption(f"자료 {len(target['source_ids'])}개 · 관련 활동 {len(target['activity_ids'])}개 · 범위가 한정된 보조 작업")
    else:st.write('현재 실행 가능한 보조 처리가 입증되지 않아 이 업무는 사람 수행으로 확정했습니다.')
    st.subheader('사람이 계속 맡을 일')
    for item in a['human_remaining']:st.markdown('- '+item)
    with st.expander('판정 근거 살펴보기'):
        labels=policy()['labels']
        st.dataframe([{'평가 항목':labels[k],'보수적 점수(5점 만점)':v['lower'],'판정 근거':v['reason']} for k,v in a['components'].items()],hide_index=True)
        st.caption(f"가능 범위 {a['score_range'][0]:.0f}~{a['score_range'][1]:.0f}점 중 보수적 하한으로 판정했습니다.")
        evidence_view(repo,assessment['workspace'],a['evidence_source_ids'])
    with st.expander('세부 활동별 판정'):
        st.dataframe([{'활동':x['activity'],'판정':x['decision'],'점수':x['score'],'적용 범위':x['scope']} for x in a['activities']],hide_index=True)
    with st.expander('선택 부서의 전체 업무'):
        st.dataframe([{'업무':r['payload']['task_name'],'전체':r['payload']['decision'],'일부':r['payload']['partial_decision'],'점수':r['payload']['score']} for r in options],hide_index=True)


def execution_view(repo,workspace,assessment,comparison):
    a=assessment['payload'];c=comparison['payload']
    st.write('선택한 업무에 맞는 자료와 실행 기능을 자동으로 연결했습니다.')
    if not a['prototype_targets']:st.subheader('사람 수행 유지');st.write(a['reason']);return
    if st.button('이 업무 실행',type='primary'):
        produce(repo,workspace,a['task_id'])
        st.session_state['completed_work_message']=True
        st.rerun()
    for target in a['prototype_targets']:
        st.markdown('### '+target['label']);st.write(target['output'])
        with st.expander(f"입력 자료 {len(target['source_ids'])}개 보기"):evidence_view(repo,workspace,target['source_ids'])
        relevant=[e for e in c['executions'] if e['capability']==target['capability']]
        if not relevant:st.warning('실행 결과가 생성되지 않아 이 범위는 사람 수행으로 유지합니다.')
        for entry in relevant:
            with st.container(border=True):
                st.write('**처리 완료 · 범위 검사 통과**' if entry['validated'] else '**검사 실패 · 사람 처리 유지**')
                st.caption(f"처리 자료 {len(entry['source_ids'])}개 · 실제 실행 {entry['seconds']:.2f}초 · 추가 API 비용 ${entry['api_cost_usd']:.4f}")
                if not entry['validated']:st.write(' / '.join(entry.get('validation_errors',[])) or entry.get('error') or '정상 출력 기준을 통과하지 못함')
                execution=repo.get(entry['execution_id']);display_output(execution['payload']['step_results'].get('work',{}))
        st.write('**사람 검토:** '+target['human_remaining'])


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


def comparison_view(repo,assessment,comparison):
    a=assessment['payload'];c=comparison['payload'];h=c['human_analysis']
    st.subheader(MODE_NAMES[c['final_mode']]);st.write(c['final_reason'])
    st.dataframe([{'비교 항목':'동일 처리 범위의 자료','기존 방식':f"{c['matched_human_source_count']}개 자료를 담당자가 확인할 범위",'프로그램':f"{c['processed_source_count']}개 실제 처리"},
        {'비교 항목':'업무 전체의 기록된 수행 단계','기존 방식':f"{h['procedure_steps']}단계",'프로그램':'표시된 일부 처리만 수행'},
        {'비교 항목':'연결된 전체 활동','기존 방식':f"{h['activity_count']}개",'프로그램':f"보조 적용 대상 {len(a['automatable_activity_ids'])}개 활동의 일부"},
        {'비교 항목':'실제 실행시간','기존 방식':'시간 비교에서 제외 — 실제 노동시간 기록 없음',
            '프로그램':f"{c['ai_seconds']:.2f}초" if c['ai_seconds'] is not None else '실행 대상 아님'},
        {'비교 항목':'추가 모델 호출 비용','기존 방식':'인건비와 다른 비용 항목','프로그램':f"${c['api_cost_usd']:.4f}"},
        {'비교 항목':'출력 검사','기존 방식':'같은 자료·원문 근거를 수용 기준으로 사용','프로그램':f"{c['attempted_executions']}회 중 {c['validated_executions']}회 범위 검사 통과"}],hide_index=True,width='stretch')
    st.caption(c['comparison_scope'])
    if h['recorded_rows_including_headers']:st.write(f"연결된 표의 원본 비어 있지 않은 행 {h['recorded_rows_including_headers']}개 · 셀 {h['recorded_cells_including_headers']}개. 헤더·안내 행을 포함합니다.")
    st.subheader('기존 방식의 실제 수행 과정')
    for i,step in enumerate(h['procedures'],1):st.write(f'{i}. {step}')
    st.subheader('최종 역할 분담')
    for item in c['human_remaining']:st.markdown('- '+item)
    with st.expander('시간·금액·인력 수치를 계산에서 제외한 이유'):
        for reason in c['excluded_metrics'].values():st.write(reason)
        st.write('자료 수와 도구 실행시간은 계산했으며, 이를 근거 없는 노동시간 절감률로 환산하지 않았습니다.')
    render_illustration(a,c)


def company_report(repo,report,assessments,comparisons):
    p=report['payload'];overview(repo,report,assessments,comparisons)
    st.subheader('부서별 최종 운영 방식')
    for department in sorted({a['payload']['department'] for a in assessments}):
        local=[a for a in assessments if a['payload']['department']==department]
        count=sum(comparisons[a['payload']['task_id']]['payload']['final_mode']=='PARTIAL_AUTOMATION' for a in local)
        st.write(f'**{department}** · 업무 {len(local)}개 중 {count}개에 보조 처리를 적용하고 최종 담당 책임은 유지합니다.')
    st.subheader('실제로 확보한 성과')
    st.write(f"서로 다른 실행 기록 {p['execution_count']}개 중 {p['validated_execution_count']}개가 정해진 출력 검사를 통과했습니다.")
    st.write(f"검사를 통과한 처리에 사용된 고유 자료 {p['actual_processed_sources']}개 · 추가 API 비용 ${p['api_cost_usd']:.4f}")
    st.caption('동일 실행을 다시 조회한 횟수는 새 실행으로 집계하지 않습니다. 작은 범위의 규칙 검사를 전체 업무 품질 인증으로 표시하지 않습니다.')
    st.subheader('노동시간과 비용 집계 범위');st.write(p['financial_scope'])
    st.write('현재 결론은 기존 역할과 승인을 유지하면서, 실제 처리·검사한 자료 정리와 점검 업무에 보조 도구를 적용하는 것입니다.')
