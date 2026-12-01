"""Shortest observed hyperlink paths; Root is depth zero, with no inferred edges."""
from collections import defaultdict,deque,Counter
from .security import source_key,notion_id,PolicyError
from .storage import now


def observed_depths(root,documents,state,with_paths=False):
    edges=defaultdict(set)
    for doc in documents:
        for url in doc.outgoing_links:
            try:edges[doc.source_id].add(source_key(url))
            except (ValueError,PolicyError):continue
    for edge in state.get('edges',[]):
        if edge.get('original') and not edge.get('inferred') and edge.get('type') in ('LINKS_TO','CHILD_OF'):
            if edge['type']=='LINKS_TO':edges[edge['source']].add(edge['target'])
    for sid,grant in state.get('grants',{}).items():
        for observation in grant.get('observations',[]):
            parent=observation.get('parent')
            if parent:edges[parent].add(sid)
    root_id=source_key(root);depth={root_id:0};paths={root_id:[root_id]};queue=deque([root_id])
    while queue:
        parent=queue.popleft()
        for child in sorted(edges[parent]):
            if child not in depth:
                depth[child]=depth[parent]+1;paths[child]=paths[parent]+[child];queue.append(child)
    return (depth,paths) if with_paths else depth


def apply_analysis_scope(settings,store,state):
    limit=settings.integer('NOTION_MAX_LINK_DEPTH',0)
    if not limit or not notion_id(state['root_url']):return
    docs=store.documents();depths,paths=observed_depths(state['root_url'],docs,state,with_paths=True)
    allowed_notion={d.source_id for d in docs if notion_id(d.url) and depths.get(d.source_id,float('inf'))<=limit}
    # External attachments must originate in an allowed page or another allowed
    # external resource. Do not use an excluded deep page as an external gateway.
    permitted=set(allowed_notion);changed=True
    edges=defaultdict(set)
    for d in docs:
        for url in d.outgoing_links:
            try:
                if not notion_id(url):edges[d.source_id].add(source_key(url))
            except (ValueError,PolicyError):continue
    for edge in state.get('edges',[]):
        if edge.get('original') and not edge.get('inferred') and edge.get('type')=='LINKS_TO' and not edge['target'].startswith('notion_'):
            edges[edge['source']].add(edge['target'])
    while changed:
        before=len(permitted)
        for sid in list(permitted):permitted.update(edges[sid])
        changed=len(permitted)!=before
    for doc in docs:
        included=doc.source_id in permitted
        previous=doc.metadata.get('analysis_scope')
        value={'included':included,'root_link_depth':depths.get(doc.source_id),'max_notion_depth':limit,
            'shortest_observed_path':paths.get(doc.source_id),
            'reason':'within_root_three_link_scope' if included else 'outside_observed_root_link_scope'}
        if previous==value:continue
        if not included:
            if doc.analysis_status!='EXCLUDED_DEPTH':doc.metadata['analysis_status_before_scope']=doc.analysis_status
            doc.analysis_status='EXCLUDED_DEPTH'
        elif doc.analysis_status=='EXCLUDED_DEPTH':doc.analysis_status=doc.metadata.pop('analysis_status_before_scope','PENDING_REVIEW')
        doc.metadata['analysis_scope']=value;store.put(doc)
    active=[];excluded=[]
    for item in state['queue']:
        if source_key(item['url']) in permitted:active.append(item)
        else:excluded.append(item)
    state['queue']=active
    existing={source_key(x['url']) for x in state.setdefault('scope_excluded_queue',[])}
    state['scope_excluded_queue'].extend(x for x in excluded if source_key(x['url']) not in existing)
    report={'at':now(),'root_depth':0,'max_notion_depth':limit,'notion_included':len(allowed_notion),
        'included_stored_sources':sum(d.source_id in permitted for d in docs),'excluded_stored_sources':sum(d.source_id not in permitted for d in docs),
        'notion_depth_counts':dict(Counter(str(depths.get(d.source_id,'UNREACHABLE')) for d in docs if notion_id(d.url))),
        'queue_excluded':len(excluded),'policy':'Shortest observed hyperlink route from Root; levels 0,1,2,3 included. Raw documents and historical results preserved. External evidence only from included source paths.'}
    state['analysis_scope']=report;state['analysis_allowed_source_ids']=sorted(permitted)
    state['analysis_excluded_source_ids']=sorted(d.source_id for d in docs if d.source_id not in permitted)
    store.event('analysis_scope_applied',report)


def in_analysis_scope(doc):
    # Earlier Runs stored a descriptive string here; only structured scope
    # metadata carries the new explicit inclusion decision.
    scope=doc.metadata.get('analysis_scope')
    return scope.get('included',True) if isinstance(scope,dict) else True


def allowed_document(doc):
    return in_analysis_scope(doc) and not doc.analysis_status.startswith('EXCLUDED')
