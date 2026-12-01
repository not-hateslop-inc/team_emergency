"""Explicit user-directed merge/edit/redefinition with original evidence."""
from copy import deepcopy
from .schemas import TaskDefinition
from .analysis import citation_excerpts,validate_tasks,compact_evidence
from .storage import digest,now
from .analysis_scope import in_analysis_scope


def repair_exact_locations(task,docs):
    repairs=[]
    def walk(value):
        if isinstance(value,list):
            for item in value:walk(item)
        elif isinstance(value,dict):
            if all(key in value for key in ('source_id','location','quote')):
                doc=docs.get(value['source_id']);quote=value['quote']
                if not doc or not doc.metadata.get('public') or doc.analysis_status.startswith('EXCLUDED') or not in_analysis_scope(doc):return
                allowed=doc.metadata.get('analysis_locations')
                segments=[s for s in doc.segments if allowed is None or s.location in allowed]
                if any(s.location==value['location'] and quote and quote in s.text for s in segments):return
                matches=[s for s in segments if quote.strip() and quote in s.text]
                if matches:
                    shortest=min(len(s.text) for s in matches);matches=[s for s in matches if len(s.text)==shortest]
                    if len(matches)==1:
                        repairs.append({'source_id':doc.source_id,'old_location':value['location'],'new_location':matches[0].location,
                            'method':'exact_quote_same_source_unique_shortest_matching_segment'})
                        value['location']=matches[0].location
                return
            for item in value.values():walk(item)
    walk(task)
    return repairs


def redefine_selected(pipeline,ids,instruction,candidate=None):
    state=pipeline.state;ids=list(dict.fromkeys(ids))
    selected=[t for t in state['tasks'] if t['task_id'] in ids]
    if not ids or len(selected)!=len(ids):raise ValueError('Select existing task IDs in the current portfolio')
    docs={d.source_id:d for d in pipeline.store.documents()}
    # Refuse to retransmit an old definition with citations outside current scope.
    checks=validate_tasks(selected,list(docs.values()))
    if any(c['metadata_issues'] or any(f['issues'] for f in c['fields'].values()) for c in checks):
        raise ValueError('Selected definition cites sources outside the active scope; rebuild scoped definitions first')
    evidence=[]
    for task in selected:
        for item in citation_excerpts(task,docs):
            if item not in evidence:evidence.append(item)
    tid=ids[0] if len(ids)==1 else 'task_'+digest('|'.join(sorted(ids)))[:16]
    data={'task_id':tid,'selected_tasks':selected,'user_request':instruction,'original_evidence':evidence,
        'previous_reviews':{t['task_id']:state.get('reviews',{}).get(t['task_id']) for t in selected},
        'known_task_ids':[t['task_id'] for t in state['tasks'] if t['task_id'] not in ids],
        'organization':state['organization'],'scope':state.get('analysis_scope')}
    result=TaskDefinition.model_validate(candidate) if candidate is not None else pipeline.ask('task_revision',data,TaskDefinition)
    task=result.model_dump();task['task_id']=tid
    repairs=repair_exact_locations(task,docs)
    if repairs:pipeline.store.event('task_revision_exact_location_repair',{'task_id':tid,'repairs':repairs,'semantic_review_still_required':True})
    remaining=[deepcopy(t) for t in state['tasks'] if t['task_id'] not in ids]
    result=validate_tasks(remaining+[task],list(docs.values()))[-1]
    if result['metadata_issues'] or any(f['issues'] for f in result['fields'].values()):
        raise ValueError('Redefinition failed deterministic source/quote/classification checks; previous tasks retained')
    for item in selected:
        state.setdefault('task_history',[]).append({'at':now(),'task':deepcopy(item),
            'review':state.get('reviews',{}).pop(item['task_id'],None),'reason':'User-directed merge or redefinition','replaced_by':tid})
        state.setdefault('review_fingerprints',{}).pop(item['task_id'],None)
    for other in remaining:
        if other.get('parent_task_id') in ids:other['parent_task_id']=tid
        other['related_task_ids']=list(dict.fromkeys(tid if key in ids else key for key in other.get('related_task_ids',[])))
    state['tasks']=remaining+[task]
    redirects=state.setdefault('task_group_redirects',{})
    for source_id in ids:
        if source_id!=tid:redirects[source_id]=tid
    for source_id,target in list(redirects.items()):
        if target in ids and target!=tid:redirects[source_id]=tid
    state.setdefault('task_revisions',[]).append({'at':now(),'source_task_ids':ids,'result_task_id':tid,'instruction':instruction})
    pipeline.save('VALIDATING')
    from .retrieval import HybridSearch
    pipeline.review_task(state['tasks'][-1],docs,HybridSearch(pipeline.s,pipeline.store,state,pipeline.provider))
