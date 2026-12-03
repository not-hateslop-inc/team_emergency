"""Explicit presentation assumptions; never written to measurement or company records."""
import math

# Fictional minutes chosen for explanation, not observed timings or industry estimates.
PRESETS={
    'library':{'manual':[5,20,5],'assisted':[2,8]},
    'finance':{'manual':[5,20,5],'assisted':[2,6]},
    'calendar':{'manual':[3,10,2],'assisted':[1,4]},
    'handover':{'manual':[5,20,5],'assisted':[2,8]},
    'feedback':{'manual':[5,25,10],'assisted':[2,10]},
    'brief':{'manual':[5,15,10],'assisted':[2,8]},
    'code':{'manual':[5,20,5],'assisted':[2,10]},
}


def nonnegative(value):
    return type(value) in (int,float) and math.isfinite(value) and value>=0


def illustrative_comparison(assessment,comparison,capability,manual,assisted):
    if capability not in PRESETS or capability not in {t['capability'] for t in assessment['prototype_targets']}:
        raise ValueError('선택 업무의 보조 범위만 예시로 비교할 수 있습니다')
    if len(manual)!=3 or len(assisted)!=2 or not all(nonnegative(v) for v in [*manual,*assisted]):
        raise ValueError('가정 시간은 0 이상의 유한한 분 단위 숫자여야 합니다')
    executions=[e for e in comparison['executions'] if e['capability']==capability]
    measured=bool(executions) and all(e['validated'] and e.get('status')=='SUCCEEDED' and nonnegative(e.get('seconds')) for e in executions)
    source_ids=sorted({sid for e in executions for sid in e['source_ids']})
    manual_seconds=sum(manual)*60;assisted_seconds=sum(assisted)*60
    if not nonnegative(manual_seconds) or not nonnegative(assisted_seconds):raise ValueError('가정 시간 합계가 너무 큽니다')
    return {'kind':'SIMULATED_HUMAN_TIME','company_observation':False,'human_performed':False,
        'task_id':assessment['task_id'],'capability':capability,'scope':'선택한 보조 작업의 동일 입력 자료. 업무 전체·승인·현장 수행 제외',
        'manual_minutes':list(manual),'assisted_minutes':list(assisted),
        'manual_human_seconds':manual_seconds,'assisted_human_seconds':assisted_seconds,
        'assumed_human_seconds_difference':manual_seconds-assisted_seconds,
        'recorded_tool_seconds':sum(e['seconds'] for e in executions) if measured else None,
        'execution_ids':[e['execution_id'] for e in executions],'source_ids':source_ids,
        'human_time_basis':'모든 사람 시간은 설명용 가정. 실제 관측·통계·업계 평균 아님',
        'tool_time_basis':'연결된 보조 실행 기록의 경과시간 합계. 화면 대기·전체 보고서 생성시간 제외',
        'quality':'미측정 — 양쪽 품질이 같다는 가정도 검증하지 않음','cost':None,'fte':None,
        'limitations':['동일한 준비 자료와 같은 검수 기준을 사용한다는 시연 조건',
            '사람 활동시간 가정과 실제 프로그램 경과시간을 서로 다른 값으로 표시',
            '실제 절감 성과·정확도·비용·인력 계산에 합산하지 않음']}
