"""Reuse reviewed candidates without paying for extraction or reclustering.

Historical analysis is only a hint: every transmitted fact is checked against
current, permitted source text. This does not mark changed documents analyzed.
"""
from copy import deepcopy
import json
from .storage import Store,digest,now


def valid_citation(cite,docs):
    doc=docs.get(cite.get('source_id'))
    if not doc or doc.access_status!='FETCHED' or not doc.metadata.get('public') or doc.analysis_status.startswith('EXCLUDED'):return False
    allowed=doc.metadata.get('analysis_locations')
    if allowed is not None and cite.get('location') not in allowed:return False
    quote=cite.get('quote','')
    return bool(quote.strip() and any(s.location==cite.get('location') and quote in s.text for s in doc.segments))


def sanitize_facts(value,docs):
    if isinstance(value,list):return [sanitize_facts(x,docs) for x in value]
    if not isinstance(value,dict):return value
    if 'evidence' in value and 'status' in value and 'value' in value:
        evidence=[c for c in value['evidence'] if valid_citation(c,docs)]
        if value['status']=='UNKNOWN' or not evidence:
            return {**value,'value':'확인 불가: 현재 허용된 원문 근거 부족','status':'UNKNOWN','evidence':[]}
        return {**value,'evidence':evidence}
    return {k:sanitize_facts(v,docs) for k,v in value.items()}


def cached_candidates(settings,store,state):
    docs={d.source_id:d for d in store.documents()}
    analyses=dict(state['analyses']);historical=[]
    # Only a previously merged child of this same parent may supply lost hints.
    manifest=settings.path('OUTPUT_DIR','./outputs')/'extraction_snapshot.json'
    if manifest.exists():
        info=json.loads(manifest.read_text(encoding='utf-8'))
        if info.get('parent_run')==store.run_id and not info.get('merge_pending'):
            child=Store(settings,info['snapshot_run']).load_run() or {}
            if child.get('parent_run')==store.run_id:
                for key,value in child.get('analyses',{}).items():
                    if key not in analyses:analyses[key]=value;historical.append(key)
    signals={};safe_analyses=[]
    for key,analysis in analyses.items():
        doc=docs.get(analysis['source_id'])
        if not doc or not doc.metadata.get('public') or doc.access_status!='FETCHED' or doc.analysis_status.startswith('EXCLUDED'):continue
        safe=deepcopy(analysis)
        safe['result']=sanitize_facts(safe['result'],docs)
        safe_analyses.append(safe)
        for i,signal in enumerate(safe['result']['task_signals']):signals[analysis['chunk']+':'+str(i)]=signal
    groups=[];deferred=[]
    candidate_groups=state.get('task_portfolio_seed_groups',state.get('task_groups',[])) if settings.flag('TASK_FOCUS_MODE') else state.get('task_groups',[])
    for group in candidate_groups:
        tid='task_'+digest('|'.join(sorted(group['signal_ids'])))[:16]
        decision=state.get('task_candidate_reviews',{}).get(tid,{})
        if not decision and any(t['task_id']==tid for t in state.get('tasks',[])):
            # Small inventories skip the separate candidate gate; their existing
            # generated definitions still participate in automatic organization.
            decision={'decision':'DEFINE','evidence':next(t['task_name']['evidence'] for t in state['tasks'] if t['task_id']==tid)}
        if decision.get('decision')!='DEFINE':continue
        if settings.flag('TASK_FOCUS_MODE'):
            ids=[k for k in group['signal_ids'] if k in signals and signals[k].get('activity',{}).get('status')!='UNKNOWN']
            if ids:groups.append({**deepcopy(group),'signal_ids':ids})
            else:deferred.append(tid)
            continue
        if not all(k in signals for k in group['signal_ids']) or not any(valid_citation(c,docs) for c in decision.get('evidence',[])):
            deferred.append(tid);continue
        groups.append(deepcopy(group))
    scope={'at':now(),'mode':'cached_candidates_current_quote_validation','eligible_groups':len(groups),
        'deferred_groups':deferred,'historical_chunk_hints':historical,'new_document_extraction':False,
        'reclustering':False,'company_collection':False,'document_analysis_status_unchanged':True,
        'note':'Definitions and independent reviews use paid API calls. Existing organization/candidate grouping is reused; changed and new documents remain pending incremental analysis.'}
    return safe_analyses,groups,signals,scope


def include_incremental_candidates(pipeline,source_ids):
    """Gate only new activity signals before adding them to the saved seeds."""
    from .analysis import analysis_chunks
    from .candidate_review import review_candidates
    docs={d.source_id:d for d in pipeline.store.documents()}
    groups=[];signals={};contexts={}
    for sid in source_ids:
        doc=docs.get(sid)
        if not doc or not doc.metadata.get('public') or doc.analysis_status.startswith('EXCLUDED'):continue
        for chunk in analysis_chunks(doc,pipeline.s,pipeline.state):
            analysis=pipeline.state['analyses'].get(chunk['chunk_id'])
            if not analysis:continue
            for i,signal in enumerate(sanitize_facts(analysis['result'],docs)['task_signals']):
                if signal['activity']['status']=='UNKNOWN':continue
                key=analysis['chunk']+':'+str(i);signals[key]=signal
                contexts[key]={'source_id':sid,'title':doc.title,'summary':analysis['result']['summary']}
                groups.append({'name':signal['task_hint'],'signal_ids':[key],'merge_reason':'Newly collected activity'})
    if not groups:return
    previous=pipeline.s.values.get('TASK_CANDIDATE_REVIEW_MIN_GROUPS')
    pipeline.s.values['TASK_CANDIDATE_REVIEW_MIN_GROUPS']='1'
    try:approved=review_candidates(pipeline,groups,signals,contexts)
    finally:
        if previous is None:pipeline.s.values.pop('TASK_CANDIDATE_REVIEW_MIN_GROUPS',None)
        else:pipeline.s.values['TASK_CANDIDATE_REVIEW_MIN_GROUPS']=previous
    seeds=pipeline.state.setdefault('task_portfolio_seed_groups',deepcopy(pipeline.state.get('task_groups',[])))
    known={tuple(sorted(g['signal_ids'])) for g in seeds}
    seeds.extend(g for g in approved if tuple(sorted(g['signal_ids'])) not in known)
    pipeline.save()
