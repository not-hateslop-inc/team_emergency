"""Bounded definition/review batches; parent thread owns all Run writes."""
import json
from pathlib import Path
from .schemas import TaskDefinition,Review
from .analysis import task_definition_order,compact_signals,compact_evidence,validate_tasks,citation_excerpts,signal_source_catalog
from .storage import digest
from .retrieval import HybridSearch


def review_key(pipeline,task,docs,check):
    excerpts=citation_excerpts(task,docs)
    key=digest(json.dumps([task,excerpts,check,pipeline.s.model('validation'),pipeline.s.get('OPENAI_REASONING_EFFORT'),
        (Path(__file__).parent/'prompts/evidence_validation.md').read_text(encoding='utf-8')],ensure_ascii=False,sort_keys=True))
    return key,excerpts


def review_batch(pipeline,tasks,docs):
    if not pipeline.s.flag('ENABLE_LLM_VALIDATION',True):return
    state=pipeline.state;checks={c['task_id']:c for c in validate_tasks(state['tasks'],list(docs.values()))}
    jobs=[]
    for task in tasks:
        key,excerpts=review_key(pipeline,task,docs,checks[task['task_id']])
        if state.setdefault('review_fingerprints',{}).get(task['task_id'])==key:continue
        jobs.append((task,key,checks[task['task_id']],{'task':task,'original_evidence':excerpts,'deterministic_checks':checks[task['task_id']]}))
    if not jobs:return
    messages=[pipeline.messages('evidence_validation',x[3]) for x in jobs]
    errors=[]
    for i,result,error in pipeline.provider.structured_many(messages,Review,role='validation',purpose='evidence_validation'):
        if error:errors.append(error);continue
        task,key,check,_=jobs[i]
        if (check['metadata_issues'] or any(f['issues'] for f in check['fields'].values())) and result.verdict=='SUPPORTED':
            result.verdict='PARTIAL';result.field_findings.append('Deterministic source/quote/classification issues remain')
        state['reviews'][task['task_id']]=result.model_dump();state['review_fingerprints'][task['task_id']]=key
        state['evidence_validation']=validate_tasks(state['tasks'],list(docs.values()));pipeline.save('VALIDATING')
    if errors:raise errors[0]


def define_in_batches(pipeline,analyses,groups,signals):
    state=pipeline.state;docs={d.source_id:d for d in pipeline.store.documents()}
    redirects=state.get('task_group_redirects',{})
    groups=[g for g in groups if ('task_'+digest('|'.join(sorted(g['signal_ids'])))[:16]) not in redirects]
    groups=task_definition_order(groups,signals)
    wanted={'task_'+digest('|'.join(sorted(g['signal_ids'])))[:16] for g in groups}|set(redirects.values())
    old=[t for t in state['tasks'] if t['task_id'] not in wanted]
    for task in old:state.setdefault('task_history',[]).append({'task':task,'review':state.get('reviews',{}).pop(task['task_id'],None),'reason':'Scoped portfolio superseded candidate'})
    state['tasks']=[t for t in state['tasks'] if t['task_id'] in wanted]
    # Finish any interrupted independent review before generating more work.
    for start in range(0,len(state['tasks']),3):review_batch(pipeline,state['tasks'][start:start+3],docs)
    search=HybridSearch(pipeline.s,pipeline.store,state,pipeline.provider)
    existing={t['task_id'] for t in state['tasks']}
    pending=[g for g in groups if 'task_'+digest('|'.join(sorted(g['signal_ids'])))[:16] not in existing]
    org=state['organization']
    context={'company_name':org.get('company_name'),'purpose':org['purpose']['value'],
        'departments':[{'name':d['name'],'roles':d['roles'],'responsibilities':[r['value'] for r in d['responsibilities']]} for d in org['departments']]}
    for start in range(0,len(pending),3):
        jobs=[]
        for group in pending[start:start+3]:
            tid='task_'+digest('|'.join(sorted(group['signal_ids'])))[:16]
            relevant=[c for c in search.search(group['name'],embedding=False) if docs[c['source_id']].metadata.get('public')]
            data={'task_id':tid,'group':group,'signals':compact_signals({k:signals[k] for k in group['signal_ids']},force=True),
                'organization':context,'retrieved_evidence':compact_evidence(relevant),'known_task_ids':sorted(existing),
                'review_checklist':'Use supplied source URLs/titles. Consolidate repeated records into common work. Participant assignments are not company operations. Unknown facts stay UNKNOWN. Interpret the modeled company within the supplied materials.'}
            data['source_catalog']=signal_source_catalog(data['signals'],docs)
            jobs.append((tid,data))
        pipeline.save('TASK_DEFINITION')
        generated=[];errors=[]
        for i,result,error in pipeline.provider.structured_many([pipeline.messages('task_definition',x[1]) for x in jobs],TaskDefinition,role='analysis',purpose='task_definition'):
            if error:errors.append(error);continue
            tid,_=jobs[i];task=result.model_dump();task['task_id']=tid
            state['tasks'].append(task);existing.add(tid);generated.append(task);pipeline.save('TASK_DEFINITION')
        if errors:raise errors[0]
        pipeline.save('VALIDATING');review_batch(pipeline,generated,docs)
    state['evidence_validation']=validate_tasks(state['tasks'],list(docs.values()))
    state['task_inventory_scope_note']='Department portfolio candidates were consolidated before definition. Each task received one integrated eight-field independent review. Further editing/redefinition is selected explicitly; exhaustive collection review is deferred.'
    pipeline.save('EXPORTING')
