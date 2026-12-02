"""Read existing definitions and activity IDs; never re-extract/redefine legacy data."""
import json
from knowledge_engine.standard_profiles import task_signature
from knowledge_engine.storage import digest
from .repository import signature


def citations(value):
    if isinstance(value,dict):
        if {'source_id','location','quote'}<=value.keys():yield value
        else:
            for child in value.values():yield from citations(child)
    elif isinstance(value,list):
        for child in value:yield from citations(child)


def sync(repo,workspace):
    state=repo.legacy(workspace);signals={}
    for a in state.get('analyses',{}).values():
        for i,s in enumerate(a.get('result',{}).get('task_signals',[])):signals[a['chunk']+':'+str(i)]=s
    groups={'task_'+digest('|'.join(sorted(g['signal_ids'])))[:16]:g for g in state.get('task_groups',[])}
    redirects=state.get('task_group_redirects',{})
    source_hashes={r[0]:r[1] for r in repo.db.execute("SELECT id,json_extract(value,'$.content_hash') FROM sources WHERE run=?",(workspace,))}
    snapshots=[]
    for task in state.get('tasks',[]):
        tid=task['task_id'];ids=set(groups.get(tid,{}).get('signal_ids',[]))
        for old,new in redirects.items():
            if new==tid:ids.update(groups.get(old,{}).get('signal_ids',[]))
        profile=state.get('standard_task_profiles',{}).get(tid,{})
        profile=profile.get('result',{}) if profile.get('task_signature')==task_signature(task) else {}
        activities=[]
        for aid in sorted(ids):
            signal=signals.get(aid)
            record=repo.put('activity_snapshots',workspace,{'activity_id':aid,'signal':signal,'missing_signal':signal is None})
            activities.append(record['id'])
        sources={c['source_id'] for c in citations([task,profile,[signals.get(i) for i in ids]])}
        payload={'task':task,'profile':profile,'activity_ids':sorted(ids),'activity_records':activities,
            'department_id':'department_'+signature(task.get('department_name'))[:16] if task.get('department_name') else None,
            'review':state.get('reviews',{}).get(tid,{}),'source_versions':{sid:source_hashes.get(sid) for sid in sorted(sources)},
            'root_url':state.get('root_url'),'scope':{'max_notion_depth':state.get('analysis_scope',{}).get('max_notion_depth')},
            'missing_activity_data':not bool(ids) or any(i not in signals for i in ids)}
        payload['task_version']=signature(payload)
        snapshots.append(repo.put('task_snapshots',workspace,payload,links=[(a,'activity') for a in activities]))
    repo.activate(workspace,snapshots)
    return snapshots
