"""Fictional per-activity inputs; never company measurements or provider prices."""
import math

LABELS={
    'manual_prepare':'사람 방식 · 자료 준비(분)',
    'manual_process':'사람 방식 · 본 처리(분)',
    'manual_review':'사람 방식 · 검수·수정(분)',
    'assisted_prepare':'AI 방식 · 사람 입력 준비(분)',
    'assisted_review':'AI 방식 · 사람 결과 검수(분)',
    'assisted_correct':'AI 방식 · 사람 수정·예외 처리(분)',
    'hourly_krw':'공통 시간당 인건비(원)',
    'manual_direct_krw':'사람 방식 · 건당 도구·운영비(원)',
    'api_krw':'AI 방식 · 건당 API 비용(원)',
    'operations_krw':'AI 방식 · 건당 기타 운영비(원)',
}
PRESETS={
    'human_favored':dict(zip(LABELS,[3,9,3,3,12,5,30000,0,500,100])),
    'automation_favored':dict(zip(LABELS,[5,35,5,0.5,2,0.5,30000,0,300,100])),
    'hybrid':dict(zip(LABELS,[5,20,5,2,6,2,30000,0,500,100])),
}


def calculate(values):
    if set(values)!=set(LABELS):raise ValueError('시간·비용 가정 항목을 모두 제공하세요')
    if any(type(v) not in (int,float) or not math.isfinite(v) or v<0 for v in values.values()):
        raise ValueError('시간·비용은 0 이상의 유한한 숫자여야 합니다')
    manual=sum(values[k] for k in ('manual_prepare','manual_process','manual_review'))
    assisted=sum(values[k] for k in ('assisted_prepare','assisted_review','assisted_correct'))
    manual_labor=manual/60*values['hourly_krw'];assisted_labor=assisted/60*values['hourly_krw']
    manual_cost=manual_labor+values['manual_direct_krw']
    assisted_cost=assisted_labor+values['api_krw']+values['operations_krw']
    results={'manual_minutes':manual,'assisted_minutes':assisted,
        'manual_labor_krw':manual_labor,'assisted_labor_krw':assisted_labor,
        'manual_total_krw':manual_cost,'assisted_total_krw':assisted_cost,
        'difference_minutes':manual-assisted,'difference_krw':manual_cost-assisted_cost}
    if any(not math.isfinite(v) or not math.isfinite(v*60) for v in results.values()):
        raise ValueError('가정값 계산 범위가 너무 큽니다')
    results.update(basis='SIMULATED',currency='KRW',company_observation=False,
        time_difference_percent=None if manual==0 else (manual-assisted)/manual*100,
        cost_difference_percent=None if manual_cost==0 else (manual_cost-assisted_cost)/manual_cost*100)
    if any(v is not None and not math.isfinite(v) for k,v in results.items() if k.endswith("_percent")):
        raise ValueError("가정 비율 계산 범위가 너무 큽니다")
    return results


def settings_rows(values):
    calculate(values)
    return [{'설정 항목':label,'예시 설정값':f'{values[key]:,g}'+('원' if key.endswith('krw') else '분')}
        for key,label in LABELS.items()]


def comparison_rows(result):
    return [
        {'비교 항목':'사람 활동시간','사람 방식':f"{result['manual_minutes']:g}분",'AI 활용 방식':f"{result['assisted_minutes']:g}분"},
        {'비교 항목':'사람 인건비 환산','사람 방식':f"{result['manual_labor_krw']:,.0f}원",'AI 활용 방식':f"{result['assisted_labor_krw']:,.0f}원"},
        {'비교 항목':'건당 총비용','사람 방식':f"{result['manual_total_krw']:,.0f}원",'AI 활용 방식':f"{result['assisted_total_krw']:,.0f}원"},
    ]


def conclusion(result):
    time=result['difference_minutes'];cost=result['difference_krw']
    if time>0 and cost>0:prefix='이 가정이라면 AI 활용 방식이 사람 활동시간과 비용 모두 유리합니다.'
    elif time<0 and cost<0:prefix='이 가정이라면 사람이 직접 처리하는 방식이 시간과 비용 모두 유리합니다.'
    elif time==0 and cost==0:prefix='이 가정에서는 두 방식의 사람 활동시간과 비용이 같습니다.'
    else:prefix='시간과 비용 결과가 엇갈리거나 한 항목이 같아 우선순위를 정해야 합니다.'
    return prefix+f' AI 활용 시 사람 활동시간은 {abs(time):g}분 '+('감소' if time>=0 else '증가')+f', 건당 비용은 {abs(cost):,.0f}원 '+('감소' if cost>=0 else '증가')+'하는 조건부 계산입니다.'
