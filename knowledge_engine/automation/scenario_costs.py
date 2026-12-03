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


PLAN_LABELS={
    'monthly_volume':'월 처리 건수(건)',
    'initial_cost_krw':'초기 개발·도입·교육 비용(원)',
    'maintenance_krw':'월 고정 유지비(원)',
    'manual_pass_percent':'사람 방식 · 최초 검수 통과율(%)',
    'assisted_pass_percent':'AI 활용 · 최초 검수 통과율(%)',
    'required_pass_percent':'도입 판단의 최소 최초 통과율(%)',
    'manual_rework_minutes':'사람 방식 · 탈락 건 추가 수정(분/건)',
    'assisted_rework_minutes':'AI 활용 · 탈락 건 추가 수정(분/건)',
}
PLAN_PRESETS={
    'human_favored':dict(zip(PLAN_LABELS,[20,100000,10000,98,80,95,5,15])),
    'automation_favored':dict(zip(PLAN_LABELS,[20,100000,10000,98,99,95,5,3])),
    'hybrid':dict(zip(PLAN_LABELS,[20,100000,10000,98,96,95,5,8])),
}


def plan_analysis(values,planning):
    base=calculate(values)
    if set(planning)!=set(PLAN_LABELS):raise ValueError('월간 경제성·품질 가정 항목을 모두 제공하세요')
    if any(type(v) not in (int,float) or not math.isfinite(v) or v<0 for v in planning.values()):
        raise ValueError('월간 경제성·품질 가정은 0 이상의 유한한 숫자여야 합니다')
    volume=planning['monthly_volume']
    if int(volume)!=volume:raise ValueError('월 처리 건수는 정수여야 합니다')
    if any(planning[k]>100 for k in planning if k.endswith('_percent')):
        raise ValueError('검수 통과율은 0~100%여야 합니다')
    manual_fail=1-planning['manual_pass_percent']/100
    assisted_fail=1-planning['assisted_pass_percent']/100
    manual_rework=manual_fail*planning['manual_rework_minutes']
    assisted_rework=assisted_fail*planning['assisted_rework_minutes']
    manual_minutes=base['manual_minutes']+manual_rework
    assisted_minutes=base['assisted_minutes']+assisted_rework
    manual_cost=base['manual_total_krw']+manual_rework/60*values['hourly_krw']
    assisted_cost=base['assisted_total_krw']+assisted_rework/60*values['hourly_krw']
    monthly_manual=manual_cost*volume
    monthly_assisted=assisted_cost*volume+planning['maintenance_krw']
    monthly_net=monthly_manual-monthly_assisted
    payback=None if volume==0 or monthly_net<=0 else planning['initial_cost_krw']/monthly_net
    results={'manual_extra_minutes':manual_rework,'assisted_extra_minutes':assisted_rework,
        'manual_expected_minutes':manual_minutes,'assisted_expected_minutes':assisted_minutes,
        'manual_expected_cost_krw':manual_cost,'assisted_expected_cost_krw':assisted_cost,
        'monthly_manual_krw':monthly_manual,'monthly_assisted_krw':monthly_assisted,
        'monthly_net_krw':monthly_net,'monthly_human_hours':(manual_minutes-assisted_minutes)*volume/60,
        'first_year_net_krw':monthly_net*12-planning['initial_cost_krw'],
        'manual_rework_cases':manual_fail*volume,'assisted_rework_cases':assisted_fail*volume,
        'payback_months':payback}
    if any(v is not None and not math.isfinite(v) for v in results.values()):
        raise ValueError('월간 경제성 계산 범위가 너무 큽니다')
    results.update(basis='SIMULATED',company_observation=False,
        quality_gate_passed=planning['assisted_pass_percent']>=planning['required_pass_percent'],
        payback_note='처리 건수 0: 회수 시점 계산 안 함' if volume==0 else
            '월간 순효과가 0 이하: 회수 불가' if monthly_net<=0 else
            '초기비용 0: 즉시 회수 조건' if planning['initial_cost_krw']==0 else '매월 같은 물량·효과가 지속된다는 가정',
        final_accuracy=None)
    return results


def planning_rows(planning):
    return [{'설정 항목':label,'예시 설정값':f'{planning[key]:,g}'+
        ('원' if key.endswith('krw') else '%' if key.endswith('percent') else '건' if key=='monthly_volume' else '분')}
        for key,label in PLAN_LABELS.items()]


def analysis_rows(analysis):
    return [
        {'분석 항목':'추가 수정 포함 건당 사람 활동시간','사람 방식':f"{analysis['manual_expected_minutes']:g}분",'AI 활용 방식':f"{analysis['assisted_expected_minutes']:g}분"},
        {'분석 항목':'추가 수정 포함 건당 비용','사람 방식':f"{analysis['manual_expected_cost_krw']:,.0f}원",'AI 활용 방식':f"{analysis['assisted_expected_cost_krw']:,.0f}원"},
        {'분석 항목':'월 예상 수정 대상(기댓값)','사람 방식':f"{analysis['manual_rework_cases']:g}건",'AI 활용 방식':f"{analysis['assisted_rework_cases']:g}건"},
        {'분석 항목':'월 총비용(유지비 포함)','사람 방식':f"{analysis['monthly_manual_krw']:,.0f}원",'AI 활용 방식':f"{analysis['monthly_assisted_krw']:,.0f}원"},
    ]


def analysis_conclusion(analysis):
    payback=analysis['payback_months']
    return (f"가정상 월간 순효과 {analysis['monthly_net_krw']:,.0f}원, 월 사람 활동시간 차이 {analysis['monthly_human_hours']:.2f}시간, "
        f"초기비용을 뺀 첫해 순효과 {analysis['first_year_net_krw']:,.0f}원. 투자비 회수: "+
        (analysis['payback_note'] if payback is None else f'{payback:.2f}개월 · '+analysis['payback_note']))


def verdict(scenario,supported,trial_passed=None):
    reasons=[];analysis=None
    if scenario['manual_minutes']<=scenario['assisted_minutes']:
        reasons.append('기본 가정에서 사람 활동시간이 줄어들지 않습니다.')
    if scenario.get('planning') and scenario.get('assumptions'):
        analysis=plan_analysis(scenario['assumptions'],scenario['planning'])
    if not supported:return {'mode':'HUMAN_ONLY','label':'사람 수행 유지','reasons':['현재 자료와 도구에 실행 가능한 보조 작업이 없습니다.']}
    if trial_passed is False:return {'mode':'HOLD','label':'도입 보류 · 시험 재검토','reasons':['선택한 실제 시험이 실패하거나 출력 범위 검사를 통과하지 못했습니다.']}
    if analysis:
        if not analysis['quality_gate_passed']:reasons.append('가정한 최초 검수 통과율이 설정한 최소 기준보다 낮습니다.')
        if scenario['planning']['monthly_volume']==0:reasons.append('월 처리 물량이 0건입니다.')
        elif analysis['monthly_net_krw']<=0:reasons.append('추가 수정·유지비를 반영한 가정상 월간 순효과가 0 이하입니다.')
        if analysis['monthly_human_hours']<=0:reasons.append('가정상 사람 활동시간이 줄어들지 않습니다.')
    else:
        if scenario['manual_minutes']<=scenario['assisted_minutes']:reasons.append('가정상 사람 활동시간이 줄어들지 않습니다.')
    if scenario['judgment']=='high':reasons.append('사람의 판단·검토 부담이 높은 조건입니다.')
    if reasons:return {'mode':'HUMAN_ONLY','label':'사람 수행 유지','reasons':reasons}
    first_year_loss=analysis is not None and analysis['first_year_net_krw']<0
    mode='EXPAND_CANDIDATE' if scenario['judgment']=='low' and not first_year_loss else 'PARTIAL_AUTOMATION'
    return {'mode':mode,'label':'자동화 확대 후보' if mode=='EXPAND_CANDIDATE' else '일부 자동화 · 사람 협업',
        'reasons':['선택한 자료 처리 활동의 가정상 시간·비용 효과가 양수입니다.',
                   '가정한 최초 검수 통과율 기준을 충족합니다.' if analysis else '상세 품질 가정은 없는 과거 예시입니다.',
                   *(['초기비용을 반영하면 첫해 순효과가 음수여서 단계적 검증이 필요합니다.'] if first_year_loss else []),
                   '확대 전 실제 검수 품질과 사람 활동시간을 확인해야 합니다.']}
