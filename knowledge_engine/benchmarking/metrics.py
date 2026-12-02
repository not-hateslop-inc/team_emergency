import math
import random
import statistics
from collections import defaultdict


def saving(baseline,target):
    return None if baseline is None or target is None or baseline<=0 else (baseline-target)/baseline*100


def quantile(values,p):
    if not values:return None
    values=sorted(values);index=(len(values)-1)*p;low=math.floor(index);high=math.ceil(index)
    return values[low]+(values[high]-values[low])*(index-low)


def describe(values):
    values=[float(x) for x in values if x is not None]
    if not values:return {'n':0,'mean':None,'median':None,'std':None,'p90':None,'p95':None,'min':None,'max':None}
    if not all(math.isfinite(v) for v in values):raise ValueError('Nonfinite metric')
    return {'n':len(values),'mean':statistics.mean(values),'median':statistics.median(values),
        'std':statistics.stdev(values) if len(values)>1 else None,'p90':quantile(values,.9),'p95':quantile(values,.95),
        'min':min(values),'max':max(values),'tail_warning':'Few observations; tail estimates unstable' if len(values)<100 else None}


def wilson(successes,total,z=1.959963984540054):
    if not total:return None
    if not 0<=successes<=total:raise ValueError('Invalid binomial counts')
    p=successes/total;den=1+z*z/total
    center=(p+z*z/(2*total))/den
    half=z*math.sqrt(p*(1-p)/total+z*z/(4*total*total))/den
    return [max(0,center-half),min(1,center+half)]


def paired_bootstrap(pairs,iterations=1000,seed=0):
    """Pairs must already be aggregated by independent case, not individual retries."""
    if len(pairs)<2:return {'n':len(pairs),'saving_percent_ci':None,'difference_ci':None}
    if not 100<=iterations<=10000:raise ValueError('Bound bootstrap workload')
    rng=random.Random(seed);savings=[];differences=[]
    for _ in range(iterations):
        sample=rng.choices(pairs,k=len(pairs));a=statistics.mean(v[0] for v in sample);b=statistics.mean(v[1] for v in sample)
        rate=saving(a,b)
        if rate is not None:savings.append(rate)
        differences.append(b-a)
    return {'n':len(pairs),'saving_percent_ci':[quantile(savings,.025),quantile(savings,.975)] if savings else None,
        'difference_ci':[quantile(differences,.025),quantile(differences,.975)],'method':'paired case bootstrap','seed':seed,'iterations':iterations}


def classification(expected,predicted):
    if len(expected)!=len(predicted) or not expected:raise ValueError('Aligned nonempty labels required')
    labels=set(expected)|set(predicted);tp=fp=fn=0
    for label in labels:
        tp+=sum(a==label and b==label for a,b in zip(expected,predicted))
        fp+=sum(a!=label and b==label for a,b in zip(expected,predicted))
        fn+=sum(a==label and b!=label for a,b in zip(expected,predicted))
    precision=tp/(tp+fp) if tp+fp else 0;recall=tp/(tp+fn) if tp+fn else 0
    return {'accuracy':sum(a==b for a,b in zip(expected,predicted))/len(expected),'precision_micro':precision,
        'recall_micro':recall,'f1_micro':2*precision*recall/(precision+recall) if precision+recall else 0}


def labor_cost(labor,rates):
    if any(part['role'] not in rates or rates[part['role']] is None for part in labor):return None
    return sum(part['seconds']/3600*rates[part['role']] for part in labor)


def unit_economics(baseline_labor_seconds,target_labor_seconds,baseline_elapsed_seconds,target_elapsed_seconds,
        hourly_rate,ai_cost,annual_volume,effective_hours):
    values=[baseline_labor_seconds,target_labor_seconds,baseline_elapsed_seconds,target_elapsed_seconds,hourly_rate,ai_cost,annual_volume,effective_hours]
    if any(not math.isfinite(v) or v<0 for v in values) or effective_hours==0:raise ValueError('Invalid economic inputs')
    human=baseline_labor_seconds/3600*hourly_rate;target=target_labor_seconds/3600*hourly_rate+ai_cost
    before=annual_volume*baseline_labor_seconds/3600;after=annual_volume*target_labor_seconds/3600
    return {'time_saving_percent':saving(baseline_elapsed_seconds,target_elapsed_seconds),
        'labor_saving_percent':saving(baseline_labor_seconds,target_labor_seconds),'human_cost':human,'target_cost':target,
        'cost_saving_percent':saving(human,target),'annual_baseline_hours':before,'annual_remaining_hours':after,
        'annual_saved_hours':before-after,'baseline_fte':before/effective_hours,'remaining_fte':after/effective_hours,
        'saved_fte':(before-after)/effective_hours,'annual_direct_economic_saving':annual_volume*(human-target)}
