"""Department-oriented consolidation of cached, depth-scoped work evidence."""
import json
from copy import deepcopy
from .schemas import TaskGroups,Organization
from .storage import digest,now
from .analysis import compact_signals


def refine_portfolio(pipeline,analyses,groups,signals):
    state=pipeline.state
    pipeline.save('TASK_PORTFOLIO_REFINEMENT')
    state.setdefault('task_portfolio_seed_groups',deepcopy(state.get('task_groups',[])))
    scoped={a['source_id'] for a in analyses}
    # The old organization can cite deeper pages; derive the current organization
    # only from authorized in-scope cached facts, without re-extracting documents.
    facts=[];seen=set()
    for analysis in analyses:
        for fact in analysis['result'].get('department_candidates',[]):
            if fact['status']=='UNKNOWN' or not fact['evidence']:continue
            key=digest(json.dumps(fact,ensure_ascii=False,sort_keys=True))
            if key not in seen:facts.append(fact);seen.add(key)
    org_key=digest(json.dumps(facts,ensure_ascii=False,sort_keys=True))
    if state.get('scoped_organization_fingerprint')!=org_key:
        organization=pipeline.ask('organization_analysis',{'department_facts':facts,
            'scope':state.get('analysis_scope'),'policy':'Use the modeled company described by these materials. Sample/fictional labels do not negate activities within this modeled company. Do not assert external real-world performance.'},Organization)
        state.setdefault('organization_history',[]).append(state.get('organization'))
        state['organization']=organization.model_dump();state['scoped_organization_fingerprint']=org_key;pipeline.save()
    nodes={};originals={}
    for group in groups:
        identity='candidate_'+digest('|'.join(sorted(group['signal_ids'])))[:16]
        originals[identity]=group
        local={k:signals[k] for k in group['signal_ids']}
        # Exact duplicate activity/trigger/result evidence is represented once.
        summaries=[]
        for signal in compact_signals(local,force=True).values():
            summaries.append({'task_hint':signal['task_hint'],'department':signal['department'],
                'activity':signal['activity'][:180],'trigger':signal['trigger'][:120],
                'outputs':[v[:120] for v in signal['outputs'][:2]]})
        unique={digest(json.dumps(v,ensure_ascii=False,sort_keys=True)):v for v in summaries}
        nodes[identity]={'name':group['name'],'observed_signals':list(unique.values()),
            'note':'Candidate work unit, not a final task. Merge only when purpose, trigger, performer and deliverable agree.'}
    # Every original candidate is accounted for. Keep all node hints compact;
    # full original facts remain available to definition/retrieval stages.
    scope=state.get('analysis_scope',{})
    stable_scope={'root_url':state['root_url'],'max_notion_depth':scope.get('max_notion_depth'),
        'allowed_source_ids':state.get('analysis_allowed_source_ids',[])}
    data={'candidates':nodes,'organization':state['organization'],'scope':stable_scope}
    def key(value):
        return digest(json.dumps([value,pipeline.messages('task_portfolio_refinement',{}),pipeline.s.model('analysis'),
            pipeline.s.get('OPENAI_REASONING_EFFORT')],ensure_ascii=False,sort_keys=True))
    fingerprint=key(data)
    previous=state.get('task_portfolio_refinement',{})
    legacy=key({**data,'scope':previous.get('scope')})
    if previous.get('fingerprint')==legacy:
        if state.get('task_portfolio_applied')==legacy:state['task_portfolio_applied']=fingerprint
        previous['fingerprint']=fingerprint
        previous['cache_migration']='Removed collection timestamps from semantic cache identity; original model result retained'
    if previous.get('fingerprint')==fingerprint:
        merged=previous['groups']
    else:
        result=pipeline.ask('task_portfolio_refinement',data,TaskGroups)
        assigned=set();merged=[]
        for group in result.groups:
            if not group.signal_ids or any(k not in nodes or k in assigned for k in group.signal_ids):
                raise ValueError('Portfolio refinement returned unknown or duplicate candidate IDs')
            assigned.update(group.signal_ids)
            expanded=sorted({sid for key in group.signal_ids for sid in originals[key]['signal_ids']})
            merged.append({'name':group.name,'signal_ids':expanded,'merge_reason':group.merge_reason})
        excluded=set(result.excluded_signal_ids)
        if not excluded<=set(nodes) or excluded&assigned:raise ValueError('Invalid portfolio exclusion IDs')
        # Omission never silently deletes a candidate: retain it for review.
        missing=set(nodes)-assigned-excluded
        for key in sorted(missing):merged.append(deepcopy(originals[key]))
        state.setdefault('task_group_history',[]).append({'at':now(),'groups':state.get('task_groups',[])})
        state['task_portfolio_refinement']={'at':now(),'fingerprint':fingerprint,'input_candidates':len(nodes),
            'groups':merged,'excluded_candidates':[{**originals[k],'reason':result.exclusion_reason} for k in sorted(excluded)],
            'retained_unassigned_candidates':sorted(missing),'scope':state.get('analysis_scope')}
        state['task_groups']=merged;pipeline.save()
    # Preserve prior definitions and critiques as history, regenerate the scoped
    # portfolio once. Unchanged refinement resumes reuse definitions by signal ID.
    if state.get('task_portfolio_applied')!=fingerprint:
        from .analysis import validate_tasks
        wanted={'task_'+digest('|'.join(sorted(group['signal_ids'])))[:16] for group in merged}
        checks={v['task_id']:v for v in validate_tasks(state['tasks'],pipeline.store.documents())
            if v['task_id'] in wanted} if any(t['task_id'] in wanted for t in state['tasks']) else {}
        kept=[]
        for task in state['tasks']:
            check=checks.get(task['task_id'])
            if check and not check['metadata_issues'] and not any(f['issues'] for f in check['fields'].values()):
                kept.append(task);continue
            state.setdefault('task_history',[]).append({'task':task,'review':state.get('reviews',{}).get(task['task_id']),
                'reason':'User requested depth-three department portfolio consolidation and redefinition'})
        state['tasks']=kept;kept_ids={t['task_id'] for t in kept}
        state['reviews']={key:value for key,value in state['reviews'].items() if key in kept_ids}
        state['review_fingerprints']={key:value for key,value in state.get('review_fingerprints',{}).items() if key in kept_ids}
        state['task_portfolio_applied']=fingerprint;pipeline.save()
    automatic=state.get('autonomous_portfolio',{})
    if automatic.get('base_fingerprint')==fingerprint:
        merged=automatic['groups'];state['task_groups']=merged
    state['task_focus_scope']={'at':now(),'source_count_with_cached_analysis':len(scoped),
        'input_candidates':len(nodes),'refined_task_groups':len(merged),'document_reextraction':False,
        'policy':'Department work definitions, merging and redefinition prioritized; source data remains preserved'}
    pipeline.define_tasks(analyses,merged,signals)
    if pipeline.s.flag('ENABLE_AUTONOMOUS_TASK_REORGANIZATION'):
        from .task_reorganization import reorganize_tasks
        reorganize_tasks(pipeline,analyses,merged,signals,fingerprint)
        state['task_focus_scope']['refined_task_groups']=len(state['task_groups'])
    if pipeline.s.flag('ENABLE_STANDARD_TASK_PROFILES'):
        from .standard_profiles import fill_standard_profiles
        fill_standard_profiles(pipeline)
