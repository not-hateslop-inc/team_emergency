"""A review-first task journey. Rendering never launches automation."""
import json
import sqlite3
import streamlit as st
from frontend.workspace_navigation import STAGES,task_picker
from knowledge_engine.automation.repository import Repository
from knowledge_engine.automation import adoption as flow
from knowledge_engine.automation import operational as op
from knowledge_engine.automation import scenario_costs as costs

MODE_LABELS={'HUMAN_ONLY':'사람 수행 우선','MOSTLY_AUTOMATED_ACTIVITY':'자료 처리 대부분 자동화 후보','HUMAN_TOOL_HYBRID':'사람·자동화 협업 후보'}


def go(stage):st.session_state['adoption_stage']=stage


def action(settings,kind,workspace,task_id,identity=None):
    repo=Repository(settings)
    try:
        if kind=='select':
            case=st.session_state['human_case_'+task_id]
            planning={key:st.session_state.get('plan_'+task_id+'_'+case+'_'+key,costs.PLAN_PRESETS[case][key]) for key in costs.PLAN_LABELS}
            flow.select_scenario(repo,workspace,task_id,case,planning)
            go(STAGES[1])
        elif kind=='evaluate':flow.evaluate(repo,workspace,task_id)
        elif kind=='review':
            a=repo.get(identity);scenario=a['payload']['scenario_snapshot']['scenario']
            flow.save_decision(repo,identity,st.session_state['review_target_'+identity],
                scenario['manual_minutes'],scenario['assisted_minutes'],basis='SIMULATED',
                confirmed=st.session_state['confirm_'+identity],note=st.session_state['note_'+identity])
            go(STAGES[2])
        elif kind=='execute':
            flow.execute_selected(repo,identity);go(STAGES[3])
    except (ValueError,RuntimeError,PermissionError,OSError,KeyError,sqlite3.Error) as exc:
        st.session_state['_adoption_error']=settings.redact(str(exc))
    finally:repo.close()


def minute(value):return '미측정' if value is None else f'{value/60:g}분'


def report_download(repo,trial,key):
    report=flow.trial_report(repo,trial['id'])
    if report['historical_selection']:st.warning('현재 선택과 다른 과거 시험 이력입니다. 당시의 가정·결과를 보존한 보고서입니다.')
    st.download_button('검토·시험 보고서 내려받기',flow.report_html(report),file_name='review_then_trial.html',mime='text/html',key=key+'_html')
    st.download_button('검토·시험 기록(JSON)',json.dumps(report,ensure_ascii=False,indent=2),file_name='review_then_trial.json',mime='application/json',key=key+'_json')


def render(settings,workspace,page):
    st.title(page)
    st.caption('업무 정리 → 사람 수행 예시 → 자동화 평가 → 선택한 작업 시험 → 비교·보고서')
    if not workspace:st.info('업무 핸드북의 자료 관리에서 회사 자료를 먼저 연결하세요.');return
    repo=Repository(settings)
    try:
        state=repo.legacy(workspace);tasks=state.get('tasks',[])
        if page=='기업 분석 보고서':company_reports(repo,workspace,tasks);return
        if not tasks:st.info('아직 정의된 업무가 없습니다. 업무 핸드북에서 자료 연결 상태를 확인하세요.');return
        options=[{'payload':{'task_id':t['task_id'],'task_name':t['task_name']['value'],'department':t.get('department_name') or '공통 업무'}} for t in tasks]
        selected,_=task_picker(options);tid=selected['payload']['task_id']
        task=next(t for t in tasks if t['task_id']==tid)
        with st.expander('선택 업무의 목적과 기존 절차'):
            st.write(op.fact_text(task.get('definition_and_purpose')))
            for step in task.get('procedure',[]):st.write('• '+op.fact_text(step))
        scenario=flow.current_scenario(repo,workspace,tid);assessment=flow.current_assessment(repo,workspace,tid)
        decision=flow.current_decision(repo,assessment) if assessment else None
        trial=flow.trial_for(repo,decision) if decision else None
        columns=st.columns(4)
        for col,label,value in zip(columns,['사람 수행 예시','자동화 평가','실행 범위 확정','시험 실행'],
            ['선택 완료' if scenario else '선택 필요','평가 완료' if assessment else '평가 전','검토 완료' if decision else '미확정',
             '완료' if trial and trial['status']=='COMPLETE' else '실패·검토 필요' if trial else '미실행']):col.metric(label,value)
        if st.session_state.get('_adoption_task')!=tid or st.session_state.get('adoption_stage') not in STAGES:
            st.session_state['adoption_stage']=STAGES[3] if trial else STAGES[2] if decision else STAGES[1] if scenario else STAGES[0]
            st.session_state['_adoption_task']=tid
        error=st.session_state.pop('_adoption_error',None)
        if error:st.error('진행을 보류했습니다. '+error)
        stage=st.radio('진행 단계',STAGES,horizontal=True,key='adoption_stage')
        if stage==STAGES[0]:scenario_step(repo,workspace,tid,scenario)
        elif not scenario:
            st.info('사람 수행 예시를 먼저 선택하세요. 화면을 여는 것만으로 도구를 실행하지 않습니다.')
            st.button('사람 수행 예시로 이동',on_click=go,args=(STAGES[0],))
        elif stage==STAGES[1]:assessment_step(repo,workspace,tid,scenario,assessment)
        elif not assessment or not decision:
            st.info('자동화 평가와 기대효과·위험 검토를 마치고 시험할 작업을 확정하세요.')
            st.button('평가·선택으로 이동',on_click=go,args=(STAGES[1],))
        elif stage==STAGES[2]:trial_step(repo,decision,trial)
        else:comparison_step(repo,assessment,decision,trial)
    except (ValueError,RuntimeError,PermissionError,OSError,KeyError,sqlite3.Error) as exc:
        st.error('진행을 보류했습니다. '+settings.redact(str(exc)))
    finally:repo.close()


def reset_planning(tid,case):
    for key,value in costs.PLAN_PRESETS[case].items():
        st.session_state['plan_'+tid+'_'+case+'_'+key]=value if key=='monthly_volume' else float(value)


def show_simulation(scenario):
    assumptions=scenario.get('assumptions')
    if not assumptions:
        st.info('이 과거 예시는 상세 비용 가정이 없습니다. 사람 수행 예시 단계에서 새로 선택하세요.');return
    result=costs.calculate(assumptions)
    st.markdown('**선택한 예시의 설정값 · 모두 가정**')
    st.caption(scenario['label']+' · '+scenario['description'])
    st.table(costs.settings_rows(assumptions))
    st.caption('판단 부담 가정: '+{'high':'높음','medium':'중간','low':'낮음'}[scenario['judgment']])
    st.markdown('**이 설정으로 계산한 한 건의 비교**')
    st.table(costs.comparison_rows(result))
    st.info(costs.conclusion(result))
    if scenario.get('planning'):
        analysis=costs.plan_analysis(assumptions,scenario['planning'])
        st.markdown('**월간 경제성·품질 가정 분석**')
        columns=st.columns(3)
        columns[0].metric('가정 월간 순효과',f"{analysis['monthly_net_krw']:,.0f}원")
        columns[1].metric('가정 첫해 순효과',f"{analysis['first_year_net_krw']:,.0f}원")
        columns[2].metric('가정 투자비 회수', '회수 시점 없음' if analysis['payback_months'] is None else f"{analysis['payback_months']:.2f}개월")
        st.table(costs.planning_rows(scenario['planning']))
        st.table(costs.analysis_rows(analysis))
        st.info(costs.analysis_conclusion(analysis))
        if not analysis['quality_gate_passed']:st.warning('가정한 최초 검수 통과율이 최소 기준에 미달합니다. 경제성이 좋아도 도입 권고를 내리지 않습니다.')
        st.caption('최초 검수 탈락률 × 탈락 건 추가 수정시간을 건당 평균 추가 시간과 비용에 반영합니다. 위 기본 시간은 통상 준비·검수·조정이고, 여기의 탈락 건 수정은 추가 작업입니다. 반복 수정·재시도 API 비용은 별도 추정하지 않으며 건당 API·운영비 가정에 포함해야 합니다. 수정 후 정확도는 미측정입니다. 회수 시점은 월간 효과가 일정하다는 가정이며 실제 급여 지출 감소·인력 감축을 뜻하지 않습니다.')
    st.caption('인건비 = 사람 활동시간 ÷ 60 × 시간당 인건비. 총비용 = 인건비 + 건당 도구·API·운영비. 모든 금액은 임의의 원화 가정이며 실제 모델 요금·청구액이 아닙니다. 월간 분석에는 초기비용·유지비·추가 수정 가정을 반영합니다. 프로그램 실행시간은 사람 활동시간에 더하지 않습니다.')


def scenario_step(repo,workspace,tid,current):
    st.subheader('1. 사람이 수행하는 조건부터 선택하세요')
    st.warning('세 예시는 설명용 가정입니다. 실제 사람 수행 기록·업계 평균이 아니며 실제 절감 성과에 합산하지 않습니다.')
    st.caption('비교 범위는 이후 선택할 자료 처리 활동 한 건입니다. 업무 전체의 현장 수행·최종 승인은 제외합니다.')
    st.table([{'예시':s['label'],'조건':s['description'],'수동 사람 시간(가정)':str(s['manual_minutes'])+'분',
               '도구 사용 시 사람 준비·검수(가정)':str(s['assisted_minutes'])+'분'} for s in flow.SCENARIOS.values()])
    default=list(flow.SCENARIOS).index(current['payload']['scenario_id']) if current else 0
    selected_case=st.radio('사람 수행 예시',list(flow.SCENARIOS),index=default,format_func=lambda k:flow.SCENARIOS[k]['label'],key='human_case_'+tid)
    defaults=(current['payload']['scenario'].get('planning') if current and current['payload']['scenario_id']==selected_case else None) or costs.PLAN_PRESETS[selected_case]
    st.button('예시 기본값으로 되돌리기',key='reset_planning_'+tid,on_click=reset_planning,args=(tid,selected_case),help='선택한 예시의 월간·품질 입력만 복원합니다. 저장한 검토·실행 이력은 바꾸지 않습니다.')
    with st.expander('월간 경제성·품질 설정 바꾸기',expanded=True):
        st.caption('모두 설명용 가정입니다. 수정 후 아래 ‘이 예시로 검토 시작’을 누르면 함께 저장합니다.')
        planning={}
        for key,label in costs.PLAN_LABELS.items():
            options={'min_value':0,'step':1,'value':int(defaults[key])} if key=='monthly_volume' else {'min_value':0.0,'step':1.0,'value':float(defaults[key])}
            if key.endswith('_percent'):options['max_value']=100.0
            planning[key]=st.number_input(label,key='plan_'+tid+'_'+selected_case+'_'+key,**options)
    preview={**flow.SCENARIOS[selected_case],'planning':planning}
    show_simulation(preview)
    st.caption('위 설정은 선택 미리보기입니다. 아래 버튼을 눌러야 평가에 사용할 조건으로 저장됩니다.')
    if current:st.caption('현재 저장된 선택: '+current['payload']['scenario']['label'])
    st.button('이 예시로 검토 시작',key='select_human_case',type='primary',on_click=action,args=(repo.settings,'select',workspace,tid))


def assessment_step(repo,workspace,tid,scenario,assessment):
    st.subheader('2. 예시 조건과 실제 도구를 함께 평가합니다')
    s=scenario['payload']['scenario'];st.info('선택한 예시: '+s['label'])
    st.button('자동화 가능성 평가하기',key='evaluate_adoption',type='primary',on_click=action,args=(repo.settings,'evaluate',workspace,tid))
    if not assessment:st.caption('위 버튼은 평가만 수행합니다. 프로토타입 실행 기록은 만들지 않습니다.');return
    a=assessment['payload'];recommendation=a['scenario_recommendation']
    st.subheader(MODE_LABELS[recommendation['mode']]);st.write(recommendation['reason'])
    st.caption('시나리오 가정에 따른 검증 전 권고입니다. 실제 도구의 지원 범위가 없으면 자동화 예시를 골라도 실행하지 않습니다.')
    show_simulation(s)
    st.table([{'항목':'수동 사람 시간','가정':str(s['manual_minutes'])+'분'},
        {'항목':'도구 사용 시 사람 준비·검수','가정':str(s['assisted_minutes'])+'분'},
        {'항목':'가정상 사람 시간 차이','가정':str(s['manual_minutes']-s['assisted_minutes'])+'분'},
        {'항목':'실제 프로그램 시간·품질·비용 효과','가정':'실행·실측 전 미확인'}])
    st.caption(f"현재 도구·자료의 보수적 적합도: {a['score']:g}/100. 성공 확률·정확도·절감률이 아닙니다.")
    st.markdown('**사람이 유지할 책임**')
    for item in a['human_remaining']:st.write('• '+item)
    with st.expander('실제 자료와 평가 근거'):
        labels=op.policy()['labels']
        st.table([{'항목':labels[k],'근거':v['reason']} for k,v in a['components'].items()])
    if not a['prototype_targets']:
        st.info('현재 실행 가능한 보조 기능 없음. 이 업무는 사람 수행을 유지합니다.');return
    targets={t['capability']:t for t in a['prototype_targets']}
    cap=st.selectbox('시험할 자료 처리 작업',list(targets),format_func=lambda k:targets[k]['label'],key='review_target_'+assessment['id'])
    st.write('만들 결과: '+targets[cap]['output']);st.caption('사람 검수: '+targets[cap]['human_remaining'])
    if recommendation['mode']=='HUMAN_ONLY':st.warning('사람 수행 우선 권고입니다. 시험하려면 자동화 채택이 아닌 검증 목적과 위험을 확인하세요.')
    with st.form('review_choice_'+assessment['id']):
        st.text_area('시험 목적과 확인할 점',value='설명용 가정 조건으로 선택한 자료 처리의 결과와 사람 검수 범위를 확인합니다.',key='note_'+assessment['id'])
        st.checkbox('가정값·위험·사람 검수·선택한 처리 범위를 확인했습니다',key='confirm_'+assessment['id'])
        st.form_submit_button('이 작업으로 시험 준비',on_click=action,args=(repo.settings,'review',workspace,tid,assessment['id']))


def trial_step(repo,decision,trial):
    st.subheader('3. 확정한 작업만 시험 실행합니다')
    d=decision['payload'];st.write('선택 작업: '+d['target']['label']);st.write('시험 목적: '+d['note'])
    st.caption('원본 수정·외부 게시·지급·승인은 수행하지 않습니다. 자료·업무·정책·코드·사람 예시가 바뀌면 다시 검토해야 합니다.')
    if trial:
        if trial['status']=='COMPLETE':st.success('선택한 작업의 시험과 범위 검사를 마쳤습니다.')
        else:st.warning('시험이 실패했거나 검사를 통과하지 못했습니다. 비교 화면에서 원인을 확인하세요.')
        st.button('결과 비교로 이동',on_click=go,args=(STAGES[3],));return
    st.button('선택한 작업 시험 실행',key='execute_reviewed_choice',type='primary',on_click=action,
        args=(repo.settings,'execute',decision['workspace'],d['task_id'],decision['id']))


def show_final(report):
    decision=report.get('final_recommendation')
    if not decision:return
    st.subheader('최종 권고: '+decision['label'])
    st.caption('선택한 보조 활동의 가정 분석과 시험 상태에 대한 권고입니다. 업무 전체의 무인 처리를 뜻하지 않습니다.')
    for reason in decision['reasons']:st.write('• '+reason)
    st.markdown('**사람이 계속 맡을 일**')
    for item in report.get('human_remaining',[]):st.write('• '+item)


def comparison_step(repo,assessment,decision,trial):
    st.subheader('4. 가정과 실제 시험 결과를 구분해서 비교합니다')
    if not trial:st.info('아직 시험하지 않았습니다. 시험 실행 단계에서 명시적으로 실행하세요.');return
    report=flow.trial_report(repo,trial['id']);c=report['comparison'] or {};e=report['expected_effect']
    if trial['status']!='COMPLETE':st.warning('시험 결과가 미완료·실패 또는 검토 필요 상태입니다. 자동화 성공으로 계산하지 않습니다.')
    show_final(report)
    show_simulation(report['human_scenario']['scenario'])
    st.markdown('**별도로 확인한 실제 시험 결과**')
    st.table([{'항목':'수동 사람 활동시간','실행 전 가정':minute(e['manual_human_seconds']),'실행 후 실측':'미측정'},
        {'항목':'도구 사용 시 사람 활동시간','실행 전 가정':minute(e['assisted_human_seconds']),'실행 후 실측':'미측정'},
        {'항목':'프로그램 실행시간','실행 전 가정':'미측정','실행 후 실측':'미측정' if c.get('ai_seconds') is None else f"{c['ai_seconds']:.2f}초"},
        {'항목':'출력 범위 검사','실행 전 가정':'선택 자료·출력 규칙','실행 후 실측':f"{c.get('validated_executions',0)} / {c.get('attempted_executions',0)} 통과"}])
    st.warning('사람 시간과 품질은 실측 전입니다. 가정상 차이를 실제 절감률·인건비·감축 인원으로 확정하지 않습니다.')
    if c:
        from frontend.guided_workspace import display_output
        for entry in c['executions']:
            if not entry['validated']:st.write('검토 필요: '+' / '.join(entry.get('validation_errors',[])))
            with st.expander('실제 처리 결과 · '+entry['label']):
                execution=repo.get(entry['execution_id']);display_output(execution['payload']['step_results'].get('work',{}))
    elif trial['payload'].get('error'):st.write(trial['payload']['error'])
    report_download(repo,trial,'task_report_'+trial['id'])
    st.button('다른 조건으로 다시 검토',on_click=go,args=(STAGES[0],))


def company_reports(repo,workspace,tasks):
    trials=flow.records(repo,workspace,'adoption_trials');decisions=flow.records(repo,workspace,'adoption_decisions')
    st.caption('기대효과를 검토한 뒤 선택해서 실행한 시험만 현재 진행 결과로 집계합니다. 기존 자동 실행 이력은 아래에서 별도로 확인합니다.')
    cols=st.columns(3)
    for col,label,value in zip(cols,['정의된 업무','저장된 검토 선택','선택 후 시험 기록'],[len(tasks),len(decisions),len(trials)]):col.metric(label,value)
    if trials:
        by_id={t['id']:t for t in trials}
        identity=st.selectbox('검토·시험 보고서',list(by_id),format_func=lambda k:by_id[k]['created_at']+' · '+by_id[k]['payload']['capability'])
        report=flow.trial_report(repo,identity);st.subheader(report['task_name']);st.write('선택 작업: '+report['selected_activity'])
        show_final(report)
        show_simulation(report['human_scenario']['scenario'])
        st.caption('위 결론은 저장된 가정의 분석입니다. 실제 시험 결과와 함께 보고서에서 확인할 수 있습니다.')
        report_download(repo,by_id[identity],'company_trial_'+identity)
    else:st.info('새 흐름에서 완료된 시험이 없습니다. 업무별 진행에서 예시 선택·평가·검토·시험을 순서대로 진행하세요.')
    previous=op.current_report(repo,workspace)
    if previous:
        with st.expander('이전 자동 실행 방식의 저장 보고서'):
            st.caption('기존 결과를 보존한 이력입니다. 새 검토 이후 실행한 성과로 집계하지 않습니다.')
            st.download_button('이전 보고서 내려받기',op.export_report(repo,previous,'html'),file_name='previous_company_report.html',mime='text/html')
            st.download_button('이전 업무표 내려받기',op.export_report(repo,previous,'csv'),file_name='previous_task_results.csv',mime='text/csv')
