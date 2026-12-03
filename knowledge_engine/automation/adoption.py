"""Evaluate -> review expected effects -> explicitly execute one selected bounded activity."""
import math
from copy import deepcopy
from pathlib import Path
from .repository import signature
from .snapshots import sync
from . import operational as op
from .workflow import implementation_version
from . import scenario_costs as costs
from knowledge_engine.storage import now
from knowledge_engine.run_lock import RunLock


SCENARIOS={
    'human_favored':{'label':'사람 수행이 유리한 가정','manual_minutes':15,'assisted_minutes':20,'judgment':'high',
        'description':'판단이 복잡하고 자동화 결과의 검토·수정 부담이 큰 경우를 가정합니다.'},
    'automation_favored':{'label':'자료 처리 대부분을 자동화하는 가정','manual_minutes':45,'assisted_minutes':3,'judgment':'low',
        'description':'준비된 입력과 명확한 처리 규칙을 사용하고 사람의 결과 확인 부담이 작은 경우를 가정합니다.'},
    'hybrid':{'label':'사람·자동화 협업이 적절한 가정','manual_minutes':30,'assisted_minutes':10,'judgment':'medium',
        'description':'반복 처리는 도구가 맡고 결과 검수·판단은 사람이 수행하는 경우를 가정합니다.'},
}

for _key,_scenario in SCENARIOS.items():
    _scenario['assumptions']=costs.PRESETS[_key].copy()
    _scenario['simulation']=costs.calculate(_scenario['assumptions'])
    _scenario['planning']=costs.PLAN_PRESETS[_key].copy()


def select_scenario(repo,workspace,task_id,scenario_id,planning=None):
    if scenario_id not in SCENARIOS:raise ValueError('제공된 세 가지 사람 수행 예시 중 하나를 선택하세요')
    scenario=deepcopy(SCENARIOS[scenario_id])
    if planning is not None:scenario['planning']=dict(planning)
    scenario['plan_analysis']=costs.plan_analysis(scenario['assumptions'],scenario['planning'])
    version=input_version(repo,workspace,task_id)
    return repo.put('human_scenarios',workspace,{'task_id':task_id,'scenario_id':scenario_id,
        'scenario':scenario,'input_version':version,'basis':'SIMULATED',
        'company_observation':False,'human_performed':False,'selected_at':now()},
        key=[task_id,version,scenario_id,now()])


def current_scenario(repo,workspace,task_id):
    version=input_version(repo,workspace,task_id)
    return next((r for r in records(repo,workspace,'human_scenarios') if r['status']!='STALE'
        and r['payload']['task_id']==task_id and r['payload']['input_version']==version),None)


def recommend(scenario,supported):
    decision=costs.verdict(scenario,supported)
    modes={'HUMAN_ONLY':'HUMAN_ONLY','EXPAND_CANDIDATE':'MOSTLY_AUTOMATED_ACTIVITY','PARTIAL_AUTOMATION':'HUMAN_TOOL_HYBRID'}
    return {'mode':modes[decision['mode']],'reason':' '.join(decision['reasons'])}


def input_version(repo,workspace,task_id):
    state=repo.legacy(workspace)
    task=next((t for t in state.get('tasks',[]) if t['task_id']==task_id),None)
    if not task:raise ValueError('해당 업무가 없습니다')
    sources=[list(r) for r in repo.db.execute("""SELECT id,json_extract(value,'$.content_hash'),
        json_extract(value,'$.access_status'),json_extract(value,'$.analysis_status'),json_extract(value,'$.platform')
        FROM sources WHERE run=? ORDER BY id""",(workspace,))]
    signals={k:{'chunk':a.get('chunk'),'task_signals':a.get('result',{}).get('task_signals',[])} for k,a in state.get('analyses',{}).items()}
    return signature({'task':task,'profiles':state.get('standard_task_profiles',{}),'reviews':state.get('reviews',{}),
        'groups':state.get('task_groups',[]),'redirects':state.get('task_group_redirects',{}),'signals':signals,
        'sources':sources,'policy':op.policy(),'tools':implementation_version(),'analysis':op.analysis_version(),
        'review_code':Path(__file__).read_text(encoding='utf-8'),
        'scenario_cost_code':Path(costs.__file__).read_text(encoding='utf-8')})


def records(repo,workspace,kind):
    return [repo.get(r[0]) for r in repo.db.execute('SELECT id FROM extension_records WHERE workspace=? AND kind=? ORDER BY rowid DESC',(workspace,kind))]


def current_assessment(repo,workspace,task_id):
    version=input_version(repo,workspace,task_id)
    scenario=current_scenario(repo,workspace,task_id)
    if not scenario:return None
    return next((r for r in records(repo,workspace,'operational_assessments') if r['status']=='COMPLETE'
        and r['payload'].get('task_id')==task_id and r['payload'].get('review_input_version')==version
        and r['payload'].get('human_scenario_id')==scenario['id']),None)


def evaluate(repo,workspace,task_id):
    scenario=current_scenario(repo,workspace,task_id)
    if not scenario:raise ValueError('사람 수행 예시를 먼저 선택하세요')
    version=input_version(repo,workspace,task_id)
    snapshot=next(s for s in sync(repo,workspace) if s['payload']['task']['task_id']==task_id)
    payload=op.evaluate_task(repo,snapshot,op.company_documents(repo,workspace))
    payload.update(review_input_version=version,stage='ASSESSED_NOT_EXECUTED',
        human_scenario_id=scenario['id'],scenario_snapshot=scenario['payload'],
        scenario_recommendation=recommend(scenario['payload']['scenario'],bool(payload['prototype_targets'])))
    return repo.put('operational_assessments',workspace,payload,status='COMPLETE',snapshot_id=snapshot['id'],
        key=['review_first',snapshot['id'],payload],links=[(snapshot['id'],'evaluated_task')])


def require_assessment(repo,identity):
    a=repo.get(identity)
    if a['kind']!='operational_assessments' or a['status']!='COMPLETE':raise ValueError('유효한 실행 전 평가가 필요합니다')
    if a['payload'].get('review_input_version')!=input_version(repo,a['workspace'],a['payload']['task_id']):
        raise ValueError('자료·업무·정책 또는 코드가 바뀌었습니다. 평가와 기대효과 검토를 다시 진행하세요')
    scenario=current_scenario(repo,a['workspace'],a['payload']['task_id'])
    if not scenario or a['payload'].get('human_scenario_id')!=scenario['id']:raise ValueError('사람 수행 예시가 변경됐습니다. 다시 평가하세요')
    repo.require_current(a)
    return a


def expected_effect(manual_minutes,assisted_minutes,basis):
    if basis not in ('SIMULATED','ESTIMATED'):raise ValueError('기대 시간은 가정 또는 추정으로만 기록합니다')
    for value in (manual_minutes,assisted_minutes):
        if value is not None and (type(value) not in (int,float) or not math.isfinite(value) or value<0 or not math.isfinite(value*60)):
            raise ValueError('기대 시간은 0 이상의 유한한 분 단위 숫자여야 합니다')
    manual=None if manual_minutes is None else manual_minutes*60
    assisted=None if assisted_minutes is None else assisted_minutes*60
    return {'basis':basis,'company_observation':False,'manual_human_seconds':manual,'assisted_human_seconds':assisted,
        'assumed_difference_seconds':None if manual is None or assisted is None else manual-assisted,
        'cost_saving':None,'quality':'미측정','program_seconds':'실행 전 미측정'}


def save_decision(repo,assessment_id,capability,manual_minutes,assisted_minutes,*,basis,confirmed,note):
    a=require_assessment(repo,assessment_id)
    if confirmed is not True:raise ValueError('기대효과와 위험·사람 검수 범위를 먼저 확인하세요')
    if not isinstance(note,str) or not 1<=len(note.strip())<=2000:raise ValueError('선택 이유와 확인할 점을 1~2,000자로 기록하세요')
    targets=[t for t in a['payload']['prototype_targets'] if t['capability']==capability]
    if len(targets)!=1:raise ValueError('평가에서 지원한 보조 작업 하나만 선택할 수 있습니다')
    selected=a['payload']['scenario_snapshot']['scenario']
    if (manual_minutes,assisted_minutes,basis)!=(selected['manual_minutes'],selected['assisted_minutes'],'SIMULATED'):
        raise ValueError('선택한 사람 수행 예시와 기대효과 조건이 다릅니다')
    effect=expected_effect(manual_minutes,assisted_minutes,basis)
    if selected.get('assumptions'):
        effect['simulation']=costs.calculate(selected['assumptions'])
        effect['assumptions']=selected['assumptions']
        if selected.get('planning'):
            effect['planning']=selected['planning']
            effect['plan_analysis']=costs.plan_analysis(selected['assumptions'],selected['planning'])
    payload={'task_id':a['payload']['task_id'],'assessment_id':a['id'],'capability':capability,
        'target':targets[0],'expected_effect':effect,'note':op.mask(note.strip(),repo.settings),'confirmed':True,
        'review_input_version':a['payload']['review_input_version'],'reviewed_at':now(),
        'actor_verified':False,'stage':'REVIEWED_NOT_EXECUTED'}
    key=[a['id'],capability,effect,note.strip()]
    return repo.put('adoption_decisions',a['workspace'],payload,status='REVIEWED',snapshot_id=a['snapshot_id'],parent_id=a['id'],
        key=key,links=[(a['id'],'reviewed_assessment')])


def current_decision(repo,assessment):
    return next((r for r in records(repo,assessment['workspace'],'adoption_decisions')
        if r['status']=='REVIEWED' and r['payload']['assessment_id']==assessment['id']),None)


def trial_for(repo,decision):
    return next((r for r in records(repo,decision['workspace'],'adoption_trials') if r['parent_id']==decision['id']),None)


def execute_selected(repo,decision_id):
    decision=repo.get(decision_id)
    if decision['kind']!='adoption_decisions' or decision['status']!='REVIEWED' or decision['payload'].get('confirmed') is not True:
        raise ValueError('기대효과 검토를 완료한 선택이 필요합니다')
    a=require_assessment(repo,decision['payload']['assessment_id'])
    target=next((t for t in a['payload']['prototype_targets'] if t['capability']==decision['payload']['capability']),None)
    if target!=decision['payload']['target']:raise ValueError('검토한 실행 범위와 현재 범위가 다릅니다')
    lock=RunLock(repo.settings.path('DATA_DIR','./data')/'locks'/('adoption_trial_'+a['workspace']+'.lock')).acquire()
    try:
        # Revalidate after acquiring the lock, before reusing or launching an execution.
        a=require_assessment(repo,a['id'])
        previous=trial_for(repo,decision)
        if previous:
            if previous['status']=='STALE':raise ValueError('기존 시험이 무효화됐습니다. 새 검토로 진행하세요')
            return previous
        snapshot=repo.require_current(a['snapshot_id']);docs=op.company_documents(repo,a['workspace'])
        try:
            executions=op.run_target(repo,snapshot,a,target,docs,request_scope=decision['id'])
            comparison=op.compare_task(repo,snapshot,a,executions,docs)
            passed=bool(executions) and all(e['validated'] for e in executions)
            payload={'task_id':a['payload']['task_id'],'decision_id':decision['id'],'comparison_id':comparison['id'],
                'capability':target['capability'],'execution_ids':[e['execution_id'] for e in executions],
                'expected_effect_snapshot':decision['payload']['expected_effect'],'stage':'TRIAL_PASSED' if passed else 'TRIAL_FAILED',
                'whole_task_automated':False,'paid_calls':0}
            links=[(decision['id'],'selected_after_review'),(comparison['id'],'trial_comparison')]
        except (ValueError,RuntimeError,PermissionError,OSError) as exc:
            payload={'task_id':a['payload']['task_id'],'decision_id':decision['id'],'capability':target['capability'],
                'execution_ids':[],'stage':'TRIAL_FAILED','error':repo.settings.redact(str(exc)),
                'expected_effect_snapshot':decision['payload']['expected_effect'],'whole_task_automated':False,'paid_calls':0}
            passed=False;links=[(decision['id'],'selected_after_review')]
        return repo.put('adoption_trials',a['workspace'],payload,status='COMPLETE' if passed else 'FAILED',
            snapshot_id=a['snapshot_id'],parent_id=decision['id'],key=decision['id'],links=links)
    finally:lock.release()



def trial_report(repo,trial_id):
    trial=repo.get(trial_id)
    if trial['kind']!='adoption_trials':raise ValueError('시험 기록이 아닙니다')
    decision=repo.get(trial['parent_id']);a=repo.get(decision['payload']['assessment_id'])
    comparison=repo.get(trial['payload']['comparison_id'])['payload'] if trial['payload'].get('comparison_id') else None
    try:scenario=current_scenario(repo,trial['workspace'],a['payload']['task_id'])
    except ValueError:scenario=None
    historical=(not scenario or scenario['id']!=a['payload']['human_scenario_id'] or trial['status']=='STALE')
    return op.mask({'kind':'REVIEW_THEN_TRIAL_REPORT','task_name':a['payload']['task_name'],
        'task_id':a['payload']['task_id'],'human_scenario':a['payload']['scenario_snapshot'],
        'recommendation':a['payload']['scenario_recommendation'],'selected_activity':decision['payload']['target']['label'],
        'review_note':decision['payload']['note'],'expected_effect':decision['payload']['expected_effect'],
        'trial':trial['payload'],'trial_id':trial['id'],'trial_status':trial['status'],'created_at':trial['created_at'],
        'simulation':decision['payload']['expected_effect'].get('simulation'),
        'final_recommendation':costs.verdict(a['payload']['scenario_snapshot']['scenario'],
            bool(a['payload']['prototype_targets']),trial['status']=='COMPLETE'),
        'human_remaining':list(dict.fromkeys(a['payload']['human_remaining']+[decision['payload']['target']['human_remaining']])),
        'comparison':comparison,'historical_selection':historical,'whole_task_automated':False,
        'actual_human_time':None,'actual_labor_saving':None,'actual_cost_saving':None,'fte_saving':None},repo.settings)


def report_html(report):
    from html import escape
    e=lambda v:escape(str(v))
    expectation=report['expected_effect'];c=report['comparison'] or {}
    minute=lambda value:'미측정' if value is None else f'{value/60:g}분'
    rows=[('수동 사람 시간',minute(expectation['manual_human_seconds']),'미측정'),
        ('도구 사용 시 사람 시간',minute(expectation['assisted_human_seconds']),'미측정'),
        ('프로그램 실행시간','실행 전 미측정','미측정' if c.get('ai_seconds') is None else f"{c['ai_seconds']:.2f}초"),
        ('출력 범위 검사','선택한 자료·출력 규칙',str(c.get('validated_executions',0))+' / '+str(c.get('attempted_executions',0)))]
    simulation=expectation.get('simulation');assumptions=expectation.get('assumptions')
    simulation_html=''
    recommendation=report.get('final_recommendation')
    if recommendation:
        simulation_html='<h3>최종 권고 · 가정과 선택 시험의 결론</h3><p>'+e(recommendation['label'])+'</p><ul>'+''.join('<li>'+e(reason)+'</li>' for reason in recommendation['reasons'])+'</ul>'
        simulation_html+='<h3>사람이 계속 맡을 일</h3><ul>'+''.join('<li>'+e(item)+'</li>' for item in report.get('human_remaining',[]))+'</ul>'
    if simulation and assumptions:
        simulation_html+='<h3>전체 가정 비교 · 건당 KRW</h3><p>'+e(costs.conclusion(simulation))+'</p>'
        for table_rows in (costs.settings_rows(assumptions),costs.comparison_rows(simulation)):
            simulation_html+='<table><tr>'+''.join('<th>'+e(k)+'</th>' for k in table_rows[0])+'</tr>'+''.join('<tr>'+''.join('<td>'+e(v)+'</td>' for v in row.values())+'</tr>' for row in table_rows)+'</table>'
        if expectation.get('planning'):
            planning=expectation['planning'];analysis=costs.plan_analysis(assumptions,planning)
            simulation_html+='<h3>월간 경제성·품질 가정</h3><p>'+e(costs.analysis_conclusion(analysis))+'</p>'
            for table_rows in (costs.planning_rows(planning),costs.analysis_rows(analysis)):
                simulation_html+='<table><tr>'+''.join('<th>'+e(k)+'</th>' for k in table_rows[0])+'</tr>'+''.join('<tr>'+''.join('<td>'+e(v)+'</td>' for v in row.values())+'</tr>' for row in table_rows)+'</table>'
            simulation_html+='<p>검수 탈락률 × 탈락 건 추가 수정시간을 건당 평균 추가 시간에 반영합니다. 통과율은 최초 검수의 가정이며 수정 후 정확도를 측정한 값이 아닙니다. 인건비 환산 효과는 실제 현금 지출 감소나 감축 인원을 뜻하지 않습니다.</p>'
        simulation_html+='<p>인건비 = 사람 활동시간 ÷ 60 × 시간당 인건비. 총비용 = 인건비 + 건당 도구·API·운영비. 모든 금액은 설명용 가정이며 실제 청구액이 아닙니다. 월간 분석에는 초기비용·고정 유지비·추가 수정 가정을 반영합니다. 실제 품질과 비용은 별도 검증 대상입니다.</p>'
    return ('<!doctype html><html lang="ko"><meta charset="utf-8"><title>검토 후 시험 실행 보고서</title>'
        '<style>body{font-family:Malgun Gothic,sans-serif;max-width:1000px;margin:40px auto;padding:20px;line-height:1.7}table{border-collapse:collapse;width:100%}td,th{border:1px solid #ddd;padding:12px;text-align:left}pre{white-space:pre-wrap}</style>'
        '<h1>검토 후 시험 실행 보고서</h1><h2>'+e(report['task_name'])+'</h2><p>선택 활동: '+e(report['selected_activity'])+'</p>'
        '<p>사람 시간은 설명용 가정입니다. 실제 사람 수행·절감액·인력 감축을 입증한 보고서가 아닙니다.</p>'
        '<p>저장 시각: '+e(report['created_at'])+' · '+('과거 선택의 시험 이력' if report['historical_selection'] else '현재 선택의 시험')+'</p>'
        '<h3>사람 수행 예시</h3><p>'+e(report['human_scenario']['scenario']['label'])+'</p><p>'+e(report['human_scenario']['scenario']['description'])+'</p>'
        +simulation_html+'<h3>실행 전 평가</h3><p>'+e(report['recommendation']['reason'])+'</p><h3>검토 목적</h3><p>'+e(report['review_note'])+'</p>'
        '<table><thead><tr><th>항목</th><th>실행 전 가정·기준</th><th>실행 후 확인</th></tr></thead><tbody>'
        +''.join('<tr>'+''.join('<td>'+e(v)+'</td>' for v in row)+'</tr>' for row in rows)+'</tbody></table>'
        '<p>프로그램 시간은 사람 활동시간과 다릅니다. 추가 모델 비용이 0이어도 전체 비용이 0이라는 뜻은 아닙니다.</p>'
        '<p>품질 동등성·실제 시간 절감·비용·FTE: 미측정. 실제 수행·검수 기록을 확보한 뒤 별도로 검증해야 합니다.</p></html>')
