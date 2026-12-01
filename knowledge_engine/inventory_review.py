"""Bounded review of task inventory and already extracted source summaries."""
import json
from .schemas import InventoryReview
from .storage import digest


def review_inventory(pipeline,inventory,uncovered):
    tasks=[{k:(v['value'] if isinstance(v,dict) and 'value' in v else v) for k,v in item.items()} for item in inventory]
    # Source quote checking happens in per-task review. Do not retransmit every
    # repeated Fact/citation just to screen summaries for potentially missed work.
    summaries=[]
    for item in uncovered:
        summaries.append({'source_id':item['source_id'],'summary':item['summary'],
            'task_signals':[{'task_hint':s['task_hint'],'activity':s['activity']['value'],
                'department':s.get('department'),'operational_status':s['operational_status']} for s in item['task_signals']]})
    task_batches=[];pending_tasks=[];task_size=0
    for item in tasks:
        length=len(json.dumps(item,ensure_ascii=False).encode())
        if pending_tasks and task_size+length>90000:task_batches.append(pending_tasks);pending_tasks=[];task_size=0
        pending_tasks.append(item);task_size+=length
    if pending_tasks:task_batches.append(pending_tasks)
    task_batches=task_batches or [[]]
    source_batches=[];pending=[];size=0
    for item in summaries:
        length=len(json.dumps(item,ensure_ascii=False).encode())
        if pending and (len(pending)>=20 or size+length>100000):source_batches.append(pending);pending=[];size=0
        pending.append(item);size+=length
    if pending:source_batches.append(pending)
    source_batches=source_batches or [[]]
    # Each source is screened once. All task batches are separately reviewed for
    # within-batch duplicates; cross-batch comparisons remain explicitly unknown.
    jobs=[{'tasks':task_batches[0],'unlinked_work_sources':batch} for batch in source_batches]
    jobs.extend({'tasks':batch,'unlinked_work_sources':[]} for batch in task_batches[1:])
    cache=pipeline.state.setdefault('inventory_review_batches',{});current=[]
    ids={t['task_id'] for t in tasks};source_ids={d.source_id for d in pipeline.store.documents()}
    for data in jobs:
        fingerprint=digest(json.dumps([pipeline.messages('inventory_review',data),InventoryReview.model_json_schema(),
            pipeline.s.model('validation'),pipeline.s.get('OPENAI_REASONING_EFFORT')],ensure_ascii=False,sort_keys=True))
        current.append(fingerprint)
        if fingerprint not in cache:
            value=pipeline.ask('inventory_review',data,InventoryReview,role='validation').model_dump()
            value['possible_duplicates']=[g for g in value['possible_duplicates'] if len(g['task_ids'])>1 and set(g['task_ids'])<=ids]
            value['uncovered_source_ids']=[sid for sid in value['uncovered_source_ids'] if sid in source_ids]
            cache[fingerprint]=value
        combined={'possible_duplicates':[],'uncovered_source_ids':[],'classification_findings':[],'missing_queries':[]}
        for key in current:
            for field,values in cache[key].items():
                for item in values:
                    if item not in combined[field]:combined[field].append(item)
        combined['scope']={'source_summary_batches_completed':min(len(current),len(source_batches)),
            'source_summary_batches_total':len(source_batches),'all_scheduled_batches_complete':len(current)==len(jobs),
            'cross_task_batch_duplicate_review_complete':len(task_batches)==1,
            'note':'Review of cached extracted summaries; not proof of whole-company work completeness.'}
        pipeline.state['task_inventory_review']=combined;pipeline.save()
    return combined
