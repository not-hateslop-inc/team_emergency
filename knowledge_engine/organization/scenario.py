"""Deterministic, provenance-aware workload and cost scenarios, with incomplete totals explicit."""
import math
import statistics
from collections import defaultdict
from knowledge_engine.automation.schemas import Baseline,Capacity,Quantity
from knowledge_engine.automation.repository import signature
from knowledge_engine.benchmarking.metrics import labor_cost

SCENARIOS=('BASELINE','CONSERVATIVE_AI','HUMAN_AI_COLLABORATION','INTEGRATED_ORGANIZATION','EXPLORATORY_ASSUMPTIONS')
FORMULA_VERSION='workload-economics-1'


def economic_summary(baseline,post,deployment,cash_saving=None):
    saving=None if baseline is None or post is None else baseline-post
    return {'annual_baseline_cost':baseline,'annual_post_cost':post,'annual_economic_capacity_saving':saving,
        'first_year_net_benefit':saving-deployment if saving is not None and deployment is not None else None,
        'payback_months':deployment/(saving/12) if deployment is not None and saving is not None and saving>0 else None,
        'realizable_cash_saving':cash_saving,'cash_note':'Capacity value does not automatically reduce salary expenditure'}


def dependency_report(snapshot_payloads,dependencies,durations=None):
    ids={p['task']['task_id'] for p in snapshot_payloads};graph={i:set() for i in ids};edges=[]
    for edge in dependencies:
        if set(edge)-{'before','after','evidence_type','source_ids','relation','assumptions'}:raise ValueError('Unknown dependency field')
        if edge['before'] not in ids or edge['after'] not in ids:raise ValueError('Dependency references unknown task')
        if edge.get('evidence_type') not in ('RECORDED','USER_PROVIDED','ESTIMATED'):raise ValueError('Dependency provenance required')
        graph[edge['after']].add(edge['before']);edges.append(edge)
    done=set();remaining=dict(graph);levels=[]
    while remaining:
        ready=sorted(k for k,v in remaining.items() if v<=done)
        if not ready:return {'status':'BLOCKED_CYCLE','edges':edges,'cycle_nodes':sorted(remaining)}
        levels.append(ready);done.update(ready);remaining={k:v for k,v in remaining.items() if k not in done}
    critical=None
    if durations and all(durations.get(i) is not None for i in ids):
        longest={}
        for level in levels:
            for tid in level:longest[tid]=durations[tid]+max((longest[p] for p in graph[tid]),default=0)
        critical=max(longest.values(),default=0)
    return {'status':'PARTIAL' if not edges else 'DECLARED_RELATIONS_ONLY','edges':edges,'levels':levels,
        'bottlenecks':[{'task_id':i,'dependent_tasks':sum(i in v for v in graph.values())} for i in ids if sum(i in v for v in graph.values())>1],
        'handoff_count':len(edges),'critical_path_seconds':critical,
        'timing_assumption':'DAG critical path with unlimited resources; staffing/arrival queues not simulated',
        'missing':'Undeclared dependencies and input/approval contracts remain unverified'}


def create_scenario(repo,workspace,scenario_type,capacity_values,options):
    if scenario_type not in SCENARIOS:raise ValueError('Unknown scenario')
    snapshots=repo.current(workspace);curr=options.get('currency','KRW');exploratory=scenario_type=='EXPLORATORY_ASSUMPTIONS'
    allowed={'currency','baseline_operating_cost','management_cost','infrastructure_cost','maintenance_cost','other_operating_cost',
        'deployment_cost','realizable_cash_saving','management_labor','dependencies','assumptions','annual_ai_budget','risk_penalty',
        'exploratory_targets','volume_factor','target_labor_factor','target_cost_factor'}
    if set(options)-allowed:raise ValueError('Unknown scenario option')
    if not exploratory and any(k in options for k in ('exploratory_targets','volume_factor','target_labor_factor','target_cost_factor')):
        raise ValueError('Assumed automation factors belong in EXPLORATORY_ASSUMPTIONS')
    capacities=[Capacity.model_validate(v) for v in capacity_values]
    if len({(v.department,v.role) for v in capacities})!=len(capacities):raise ValueError('Duplicate role capacity')
    cap={(v.department,v.role):v for v in capacities};sources=[];links=[];rows=[];missing=[];used_activities=set();roles=defaultdict(lambda:{'baseline_hours':0,'post_hours':0})
    before_durations={};after_durations={}
    for capacity in capacities:
        record=repo.put('role_capacities',workspace,{**capacity.model_dump(),'effective_hours':capacity.effective_hours})
        links.append((record['id'],'capacity'))
    overheads={}
    for key in ('baseline_operating_cost','management_cost','infrastructure_cost','maintenance_cost','other_operating_cost','deployment_cost','realizable_cash_saving'):
        q=Quantity.model_validate(options[key]) if key in options else Quantity(unit=curr)
        if q.unit!=curr:raise ValueError('Mixed currencies require explicit external conversion before scenario input')
        if not exploratory and q.evidence_type in ('ESTIMATED','SIMULATED'):raise ValueError('Assumed cost belongs in exploratory scenario')
        overheads[key]=q.model_dump()
    management=options.get('management_labor',[])
    for item in management:
        q=Quantity.model_validate(item['annual_hours'])
        if q.unit!='hours/year':raise ValueError('Management workload must use hours/year')
        if not exploratory and q.evidence_type in ('ESTIMATED','SIMULATED'):raise ValueError('Assumed management labor requires exploratory scenario')
        if q.value is None:missing.append('Unknown AI management labor: '+item['role']);continue
        roles[(item['department'],item['role'])]['post_hours']+=q.value
    if scenario_type!='BASELINE' and 'management_labor' not in options:missing.append('AI management workload not supplied')
    ai_budget=options.get('annual_ai_budget')
    if ai_budget is not None and (not math.isfinite(ai_budget) or ai_budget<0):raise ValueError('Invalid annual AI budget')
    ai_spent=0.0
    for snap in snapshots:
        repo.require_current(snap);payload=snap['payload'];task=payload['task'];sid=snap['id'];tid=task['task_id']
        baselines=[b for b in repo.list(workspace,'human_baselines',snapshot_id=sid) if b['status']!='STALE'
            and (exploratory or b['payload']['evidence_type'] in ('MEASURED','RECORDED'))]
        if not baselines:
            missing.append(tid+': human baseline/annual volume missing');rows.append({'task_id':tid,'department':task.get('department_name'),
                'mode':'UNVERIFIED','baseline_hours':None,'post_hours':None,'baseline_cost':None,'post_cost':None});continue
        baseline_record=baselines[0];baseline=Baseline.model_validate(baseline_record['payload']);links.append((baseline_record['id'],'baseline'))
        if baseline.currency!=curr:raise ValueError('Baseline currency mismatch')
        volume=baseline.annual_volume.value
        if not exploratory and any(q.evidence_type not in ('MEASURED','RECORDED','UNKNOWN') for q in
            [baseline.annual_volume,baseline.elapsed_seconds,baseline.direct_cost,*baseline.hourly_rates.values()]):
            missing.append(tid+': quantities not recorded/measured');continue
        if volume is None:missing.append(tid+': annual volume unknown');continue
        if used_activities&set(payload['activity_ids']):raise ValueError('Activity overlap would double count organization workload')
        used_activities.update(payload['activity_ids'])
        factor=options.get('volume_factor',1)
        if not math.isfinite(factor) or factor<0:raise ValueError('Invalid volume factor')
        volume*=factor;rates={role:q.value for role,q in baseline.hourly_rates.items()}
        labor_seconds=sum(p.seconds for p in baseline.labor);per_role=defaultdict(float)
        before_durations[tid]=baseline.elapsed_seconds.value;after_durations[tid]=baseline.elapsed_seconds.value
        for part in baseline.labor:per_role[part.role]+=part.seconds
        before_unit=labor_cost([p.model_dump() for p in baseline.labor],rates)
        before_unit=None if before_unit is None or baseline.direct_cost.value is None else before_unit+baseline.direct_cost.value
        target_labor=labor_seconds;target_cost=before_unit;target_roles=dict(per_role);mode='HUMAN_ONLY';metric_id=None
        options_found=[]
        if scenario_type!='BASELINE':
            for metric in repo.list(workspace,'metric_results',snapshot_id=sid):
                if metric['status']=='STALE' or metric['payload']['split']!='FINAL':continue
                if not metric['payload'].get('activity_scope',{}).get('covers_full_task'):continue
                if set(metric['payload']['activity_scope']['activity_ids'])!=set(payload['activity_ids']):continue
                for arm,verdict in metric['payload']['decisions'].items():
                    if not verdict.startswith('VERIFIED_'):continue
                    if scenario_type=='CONSERVATIVE_AI' and arm!='AI_ONLY':continue
                    stat=metric['payload']['arms'][arm]
                    if stat['currencies']!=[curr]:continue
                    if stat['labor_seconds']['mean'] is None or stat['cost']['mean'] is None:continue
                    if before_unit is None or stat['cost']['mean']>=before_unit or stat['labor_seconds']['mean']>=labor_seconds:continue
                    # Low-risk scenario requires a complete risk assessment and no unresolved high-impact event.
                    if scenario_type=='CONSERVATIVE_AI':
                        assessments=repo.list(workspace,'task_assessments',snapshot_id=sid)
                        if not any(a['status']=='ASSESSMENT_COMPLETE' and not a['payload']['risks'] for a in assessments):continue
                    measured_runs=[repo.get(i)['payload'] for i in metric['payload']['run_ids'] if repo.get(i)['payload']['arm']==arm]
                    role_samples=defaultdict(list)
                    all_roles={l['role'] for r in measured_runs for l in r['measurement']['labor']}
                    for role in all_roles:
                        role_samples[role]=[sum(l['seconds'] for l in r['measurement']['labor'] if l['role']==role) for r in measured_runs]
                    options_found.append((stat['cost']['mean'],stat['labor_seconds']['mean'],arm,metric,
                        {r:statistics.mean(v) for r,v in role_samples.items()}))
            if options_found:
                department=task.get('department_name') or '미분류'
                feasible=[]
                for option in options_found:
                    candidate_cost,candidate_labor,arm,metric,candidate_roles=option
                    if ai_budget is not None and ai_spent+candidate_cost*volume>ai_budget:continue
                    overflow=False
                    for role,seconds in candidate_roles.items():
                        capacity=cap.get((department,role));load=roles[(department,role)]['post_hours']+seconds*volume/3600
                        if capacity and capacity.available_fte is not None and max(load/capacity.effective_hours,capacity.minimum_fte,capacity.peak_fte)>capacity.available_fte:overflow=True
                    if not overflow:feasible.append(option)
                selected=min(feasible,key=lambda v:(v[0],v[1],v[2])) if feasible else None
                # Budget is a conservative bound on total selected target execution costs, not just API cost.
                if selected:
                    candidate_cost,candidate_labor,arm,metric,candidate_roles=selected
                    target_cost=candidate_cost;target_labor=candidate_labor;target_roles=candidate_roles;mode=arm;metric_id=metric['id']
                    after_durations[tid]=metric['payload']['arms'][arm]['elapsed_seconds']['mean']
                    ai_spent+=candidate_cost*volume;links.append((metric_id,'validated_comparison'))
            if exploratory and tid in options.get('exploratory_targets',{}):
                assumed=options['exploratory_targets'][tid]
                if not options.get('assumptions'):raise ValueError('Exploratory targets require stated assumptions')
                target_labor=assumed['labor_seconds'];target_cost=assumed['cost'];target_roles=assumed['role_seconds'];mode='ASSUMED_AUTOMATION'
                if any(not math.isfinite(v) or v<0 for v in [target_labor,target_cost,*target_roles.values()]):raise ValueError('Invalid assumed target')
                if abs(sum(target_roles.values())-target_labor)>1e-6:raise ValueError('Assumed role workload does not sum to total')
        target_labor*=options.get('target_labor_factor',1);target_cost=target_cost*options.get('target_cost_factor',1) if target_cost is not None else None
        if target_labor<0 or not math.isfinite(target_labor) or target_cost is not None and (target_cost<0 or not math.isfinite(target_cost)):raise ValueError('Invalid sensitivity factors')
        department=task.get('department_name') or '미분류'
        for role,seconds in per_role.items():roles[(department,role)]['baseline_hours']+=seconds*volume/3600
        for role,seconds in target_roles.items():roles[(department,role)]['post_hours']+=seconds*volume/3600*options.get('target_labor_factor',1)
        rows.append({'task_id':tid,'department':department,'activity_ids':payload['activity_ids'],'mode':mode,
            'residual_type':'AI_EXECUTED' if mode=='AI_ONLY' else 'AI_EXECUTED_HUMAN_REVIEWED' if mode=='HUMAN_AI_HYBRID' else 'HUMAN_ONLY',
            'annual_volume':volume,'baseline_hours':volume*labor_seconds/3600,'post_hours':volume*target_labor/3600,
            'baseline_cost':volume*before_unit if before_unit is not None else None,'post_cost':volume*target_cost if target_cost is not None else None,
            'baseline_id':baseline_record['id'],'metric_result_id':metric_id,'evidence_type':'ESTIMATED' if exploratory else baseline.evidence_type,
            'human_approval_roles':task.get('approval_roles',[])})
    role_rows=[];constraints=[]
    for (department,role),values in sorted(roles.items()):
        capacity=cap.get((department,role));before=after=None
        if capacity:
            before=values['baseline_hours']/capacity.effective_hours
            after=max(values['post_hours']/capacity.effective_hours,capacity.minimum_fte,capacity.peak_fte)
            if capacity.available_fte is not None and after>capacity.available_fte:constraints.append(f'{department}/{role}: insufficient available role capacity')
        else:missing.append(f'{department}/{role}: effective capacity missing')
        role_rows.append({'department':department,'role':role,**values,'baseline_fte':before,'post_fte':after,
            'saved_capacity_fte':before-after if before is not None and after is not None else None,
            'effective_hours':capacity.effective_hours if capacity else None,'capacity':capacity.model_dump() if capacity else None})
    departments={}
    for department in {r['department'] for r in role_rows}:
        local=[r for r in role_rows if r['department']==department]
        departments[department]={key:sum(r[key] for r in local) if all(r[key] is not None for r in local) else None
            for key in ('baseline_hours','post_hours','baseline_fte','post_fte','saved_capacity_fte')}
    complete_rows=[r for r in rows if r.get('baseline_hours') is not None]
    partial_baseline=sum(r['baseline_cost'] for r in rows) if rows and all(r['baseline_cost'] is not None for r in rows) else None
    partial_post=sum(r['post_cost'] for r in rows) if rows and all(r['post_cost'] is not None for r in rows) else None
    base_overhead=overheads['baseline_operating_cost']['value'];post_keys=('management_cost','infrastructure_cost','maintenance_cost','other_operating_cost')
    baseline_cost=partial_baseline+base_overhead if partial_baseline is not None and base_overhead is not None else None
    post_cost=partial_post+sum(overheads[k]['value'] for k in post_keys) if partial_post is not None and all(overheads[k]['value'] is not None for k in post_keys) else None
    if scenario_type=='BASELINE':post_cost=baseline_cost
    # Management labor is workload only; its monetary cost must be explicitly included once in management_cost.
    if management and overheads['management_cost']['value'] is None:missing.append('Monetary cost of AI management labor not provided')
    dependencies=dependency_report([s['payload'] for s in snapshots],options.get('dependencies',[]),after_durations)
    dependencies['baseline_critical_path_seconds']=dependency_report([s['payload'] for s in snapshots],options.get('dependencies',[]),before_durations).get('critical_path_seconds')
    if dependencies['status']=='BLOCKED_CYCLE':constraints.append('Task dependency cycle')
    total_fte=sum(r['post_fte'] for r in role_rows) if role_rows and all(r['post_fte'] is not None for r in role_rows) and len(complete_rows)==len(snapshots) else None
    baseline_fte=sum(r['baseline_fte'] for r in role_rows) if total_fte is not None else None
    payload={'scenario_type':scenario_type,'formula_version':FORMULA_VERSION,'currency':curr,'task_rows':rows,'role_rows':role_rows,'departments':departments,
        'coverage':{'tasks_total':len(snapshots),'tasks_with_workload':len(complete_rows),'fraction':len(complete_rows)/len(snapshots) if snapshots else None},
        'known_workload_baseline_hours':sum(r['baseline_hours'] for r in complete_rows) if complete_rows else None,
        'known_workload_post_hours':sum(r['post_hours'] for r in complete_rows) if complete_rows else None,
        'annual_baseline_hours':sum(r['baseline_hours'] for r in complete_rows) if complete_rows and len(complete_rows)==len(snapshots) else None,
        'annual_post_hours':sum(r['post_hours'] for r in complete_rows)+sum(Quantity.model_validate(i['annual_hours']).value or 0 for i in management)
            if complete_rows and len(complete_rows)==len(snapshots) and not any('management labor' in m.lower() or 'management workload' in m.lower() for m in missing) else None,
        'baseline_fte':baseline_fte,'required_fte':total_fte,'saved_capacity_fte':baseline_fte-total_fte if total_fte is not None else None,
        'economics':economic_summary(baseline_cost,post_cost,overheads['deployment_cost']['value'],overheads['realizable_cash_saving']['value']),
        'cost_inputs':overheads,'missing_information':missing,'constraints':constraints,'dependencies':dependencies,
        'management_labor':management,'inputs':options,'capacity_inputs':[c.model_dump() for c in capacities],
        'basis':'ESTIMATED' if exploratory else 'RECORDED_BASELINE_AND_VERIFIED_BENCHMARKS',
        'optimization_method':'deterministic feasible candidate cost selection; not a proven global optimum',
        'organization_proposals':[{'type':'shared_support_review','role':role,'departments':sorted({r['department'] for r in role_rows if r['role']==role}),
            'status':'NEEDS_ROLE_AUTHORITY_AND_TIMING_REVIEW'} for role in {r['role'] for r in role_rows} if len({r['department'] for r in role_rows if r['role']==role})>1],
        'limitations':['FTE is aggregate workload capacity, not employee headcount','Task/activity effects are never added twice',
            'No duplicate elimination saving is assumed from task merging','Unknown baseline/overheads block whole-company totals',
            'Unverified automation retains human execution','Management costs and labor must cover monitoring, exception handling, data quality, maintenance and security']}
    scenario=repo.put('organization_scenarios',workspace,{'scenario_type':scenario_type,'options':options,'capacity':capacity_values,
        'snapshot_ids':[s['id'] for s in snapshots],'input_records':[v[0] for v in links]},links=[(s['id'],'task_version') for s in snapshots]+links)
    return repo.put('scenario_results',workspace,payload,parent_id=scenario['id'],
        status='BLOCKED' if constraints else 'PARTIAL' if missing or total_fte is None else 'ESTIMATED' if exploratory else 'CALCULATED',
        links=[(scenario['id'],'scenario')]+[(s['id'],'task_version') for s in snapshots]+links)


def sensitivity(repo,workspace,capacities,options):
    results=[]
    for label,volume,labor,cost in [('conservative',1.2,1.2,1.2),('base',1,1,1),('optimistic',.8,.8,.8)]:
        values={**options,'volume_factor':volume,'target_labor_factor':labor,'target_cost_factor':cost,
            'assumptions':options.get('assumptions',[])+[label+': volume/target labor/target variable cost factors; not a statistical confidence interval']}
        record=create_scenario(repo,workspace,'EXPLORATORY_ASSUMPTIONS',capacities,values)
        results.append({'label':label,'result_id':record['id'],'economics':record['payload']['economics'],'required_fte':record['payload']['required_fte'],'basis':'ESTIMATED'})
    return results
