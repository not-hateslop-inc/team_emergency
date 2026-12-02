"""Evidence-aware comparison and conditional workload estimates for one task."""
import json
import math
import uuid
from .education_agent import TASK_ID, LABELS, empty_packet, validate, measurements, init_tables
from .storage import now
from .education_outcomes import outcome_summary,linked_cost,task_cost_summary


RESIDUAL_WORK = [
    '공식 교육 시각·원문 최신성 확인 및 자료 담당자 조율',
    '상충·누락 자료 보완과 변경 공지 검토',
    '게시 권한·승인 절차 확정과 최종 결과 검수',
    '강의 진행·교육용 API 키 배부 등 별도 활동',
]


def redesign_plan():
    return [
        {'순서':1,'기존 활동':'여러 자료에서 일정·준비물·제출 방법 조회','재설계 제안':'회차 ID로 자료를 묶어 한 번 조회하고 출처 스냅샷 보존','역할':'자동화 / 원문 담당자 확인','상태':'이 업무의 로컬 조회 구현'},
        {'순서':2,'기존 활동':'회차·필수값·일정 대조','재설계 제안':'코드로 검사하고 누락·충돌을 담당자에게 반환','역할':'자동화 + 교육부 예외 확인','상태':'구현'},
        {'순서':3,'기존 활동':'공지 작성·게시 여부 확인','재설계 제안':'검증 통과 시 로컬 공지 저장, 동일 회차 공지 재사용','역할':'자동화 / 실제 게시 승인자 확인 필요','상태':'로컬 시연만 구현'},
        {'순서':4,'기존 활동':'부서 간 일정·권한·자료 수정 조율','재설계 제안':'예외 목록을 교육부가 취합해 해당 담당자와 해결','역할':'교육부 + 일정·게시판 담당(확인 필요)','상태':'운영 제안·팀 합의 전'},
    ]


def readiness(packet):
    missing=[]
    for key,label in LABELS.items():
        probe={**packet,'fields':empty_packet(packet['session_id'],packet['demo'])['fields']};probe['fields'][key]=packet['fields'][key]
        reasons=[r for r in validate(probe,packet) if not r.endswith('누락: 확인 필요')]
        if not packet['fields'][key] or reasons:missing.append(label)
    # Cross-field schedule/date conflicts also make the schedule unusable.
    issues=validate(packet,packet)
    if any('충돌' in r for r in issues) and LABELS['schedule'] not in missing:missing.append(LABELS['schedule'])
    return {'satisfied':len(LABELS)-len(missing),'required':len(LABELS),'missing':missing,'reasons':issues,
            'ready':not issues,'basis':'필수 입력 충족 수이며 AI 대체 점수가 아님'}


def comparison(record, observation=None):
    observation=observation or {};values=observation.get('values',{})
    result={'execution_id':record['execution_id'],'measurement_id':observation.get('measurement_id'),
            'demo':bool(record['demo'] or record.get('input_snapshot',{}).get('team_schedule') or observation.get('kind')=='synthetic_example'),'observation_kind':observation.get('kind','user_reported'),'scope':observation.get('scope',''),'comparable':False,
            'reasons':[],'metrics':{},'program_elapsed_seconds':record['elapsed_seconds'],
            'api':record['api'],'generation_api':record.get('generation_api'),'draft_id':record.get('draft_id'),'sample_count':1 if observation else 0}
    reasons=result['reasons']
    if not observation:reasons.append('실측 기록 없음')
    elif observation.get('execution_id')!=record['execution_id']:reasons.append('실측 기록과 실행 ID 일치 확인 필요')
    if record['status']!='READY':reasons.append('게시 완료 실행이 아니므로 수행 효과 비교 보류')
    if record.get('reused_post'):reasons.append('기존 공지 재사용 실행은 신규 공지 수행 비교에서 제외')
    if not observation.get('same_scope_confirmed') or not observation.get('scope','').strip():
        reasons.append('동일 입력·산출물·검수 기준 확인 필요')
    metrics=result['metrics']
    for key in ('manual_seconds','ai_human_seconds','manual_cost_krw','ai_cost_krw'):
        metrics[key]=values.get(key)
    for prefix,den,num in [('manual','manual_reviewed_items','manual_correct_items'),
                           ('ai','reviewed_items','correct_items'),
                           ('manual_exception','manual_exception_cases','manual_handled_exceptions'),
                           ('ai_exception','ai_exception_cases','ai_handled_exceptions')]:
        metrics[prefix+'_rate_percent']=values[num]/values[den]*100 if values.get(den,0)>0 and num in values else None
    for key in ('human_seconds_saved','human_time_reduction_percent','cost_saved_krw',
                'cost_reduction_percent','accuracy_delta_pp','exception_delta_pp'):metrics[key]=None
    result['comparable']=not reasons
    if not reasons:
        for manual,ai,delta,percent in [
            ('manual_seconds','ai_human_seconds','human_seconds_saved','human_time_reduction_percent'),
            ('manual_cost_krw','ai_cost_krw','cost_saved_krw','cost_reduction_percent')]:
            if manual in values and ai in values:
                metrics[delta]=values[manual]-values[ai]
                if values[manual]>0:metrics[percent]=metrics[delta]/values[manual]*100
        for before,after,out in [('manual_rate_percent','ai_rate_percent','accuracy_delta_pp'),
                                 ('manual_exception_rate_percent','ai_exception_rate_percent','exception_delta_pp')]:
            if metrics[before] is not None and metrics[after] is not None:metrics[out]=metrics[after]-metrics[before]
    result['status']='WAITING' if reasons else ('MEASURED' if all(metrics[k] is not None for k in
        ('human_seconds_saved','cost_saved_krw','accuracy_delta_pp','exception_delta_pp')) else 'PARTIAL')
    result['outcome_summary']=outcome_summary(record,observation, result)
    return result


def projection(compared, annual_runs=None, annual_hours_per_person=None):
    for value in (annual_runs,annual_hours_per_person):
        if value is not None and (isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value) or value<=0):
            raise ValueError('연간 업무 횟수·1인 가용 시간은 0보다 큰 유한한 수여야 합니다')
    if annual_runs is not None and not float(annual_runs).is_integer():raise ValueError('연간 업무 횟수는 정수여야 합니다')
    result={'kind':'시연용 조건부 추정' if compared['demo'] else '조건부 업무량 추정',
        'assumptions':{'annual_runs':annual_runs,'annual_hours_per_person':annual_hours_per_person},
        'manual_annual_hours':None,'residual_annual_hours':None,'annual_hours_saved':None,
        'annual_cost_saved_krw':None,'manual_workload_fte':None,'residual_workload_fte':None,
        'workload_fte_difference':None,'headcount_reduction':None,'residual_work':RESIDUAL_WORK,
        'limitations':['이 업무 1건의 관측을 동일하게 반복한다는 가정. 전사·부서 전체에 일반화하지 않음',
                      'FTE는 가정한 가용 시간 대비 업무량 비중이며 실제 감축·채용 인원 수가 아님',
                      '다른 업무·피크 수요·조율·품질·최소 배치 인원이 없어 조직 인원 판정은 확인 필요']}
    if not compared['comparable'] or annual_runs is None:return result
    metrics=compared['metrics']
    if metrics['human_seconds_saved'] is not None:
        result.update(manual_annual_hours=metrics['manual_seconds']*annual_runs/3600,
                      residual_annual_hours=metrics['ai_human_seconds']*annual_runs/3600,
                      annual_hours_saved=metrics['human_seconds_saved']*annual_runs/3600)
        if annual_hours_per_person is not None:
            result.update(manual_workload_fte=result['manual_annual_hours']/annual_hours_per_person,
                          residual_workload_fte=result['residual_annual_hours']/annual_hours_per_person,
                          workload_fte_difference=result['annual_hours_saved']/annual_hours_per_person)
    if metrics['cost_saved_krw'] is not None:result['annual_cost_saved_krw']=metrics['cost_saved_krw']*annual_runs
    if any(isinstance(v,(int,float)) and not math.isfinite(v) for v in result.values()):
        raise ValueError('업무량 산출 범위를 넘었습니다. 실측값과 가정을 확인하세요')
    return result


def workflow_status(packet, runs):
    check=readiness(packet);actual=[r for r in runs if not r['demo'] and not r.get('input_snapshot',{}).get('team_schedule')]
    latest=actual[0] if actual else None
    return [
        {'단계':'1 · 기업 업무 데이터 수집','현재 상태':'기존 저장 자료 재사용·전체 수집은 미완료'},
        {'단계':'2 · 업무 정의 및 분해','현재 상태':'저장된 업무 정의에서 교육 준비·공지 활동 1건 선택'},
        {'단계':'3 · 부서 내·부서 간 업무 재설계','현재 상태':'아래 역할·예외 처리 제안 작성·운영 합의 필요'},
        {'단계':'4 · AI 대체 평가','현재 상태':f"선택 입력 {check['satisfied']}/{check['required']} 충족 · 대체 효과 정량 평가는 실측 필요"},
        {'단계':'5 · 프로토타입 실행','현재 상태':'실제 최근 실행 '+(latest['status'] if latest else '미실행')+' · 합성 시연과 별도'},
        {'단계':'6 · 기존·AI 비교 검증','현재 상태':'동일 범위 실측 기록을 선택해 비교·미측정은 빈값 유지'},
        {'단계':'7 · 잔존 업무·인력·비용','현재 상태':'실측+업무량 가정으로 조건부 산출 · 실제 조직 인원 감축은 미판정'},
    ]


def saved_reports(store):
    init_tables(store)
    return [json.loads(r[0]) for r in store.db.execute(
        'SELECT value FROM education_reports WHERE run=? AND task=? ORDER BY rowid DESC',(store.run_id,TASK_ID))]


def save_report(store, execution_id, measurement_id, annual_runs=None, annual_hours_per_person=None):
    init_tables(store)
    row=store.db.execute('SELECT value FROM education_executions WHERE execution_id=? AND run=? AND task=?',
                         (execution_id,store.run_id,TASK_ID)).fetchone()
    if not row:raise ValueError('해당 Run의 실행 기록 없음')
    record=json.loads(row[0])
    observation=next((m for m in measurements(store,execution_id) if m['measurement_id']==measurement_id),None)
    if not observation:raise ValueError('해당 실행의 실측 기록을 선택하세요')
    compared=comparison(record,observation)
    report={'report_id':uuid.uuid4().hex,'created_at':now(),'run_id':store.run_id,'task_id':TASK_ID,
        'execution_id':execution_id,'demo':compared['demo'],'comparison':compared,
        'projection':projection(compared,annual_runs,annual_hours_per_person),
        'execution_snapshot':record,'measurement_snapshot':observation,'redesign_proposal':redesign_plan(),
        'outcome_summary':compared['outcome_summary'],'linked_api_cost':linked_cost(record),
        'task_api_cost_snapshot':task_cost_summary(store)}
    with store.db:
        store.db.execute('INSERT INTO education_reports VALUES (?,?,?,?,?)',
                         (report['report_id'],store.run_id,TASK_ID,execution_id,json.dumps(report,ensure_ascii=False,allow_nan=False)))
    return report
