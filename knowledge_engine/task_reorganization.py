"""Autonomous activity-level splitting/recombination with staged, reviewed adoption."""
import json
from copy import deepcopy
from .schemas import TaskReorganization,TaskDefinition,Review
from .storage import digest,now
from .analysis import compact_signals,compact_evidence,signal_source_catalog,validate_tasks,citation_excerpts
from .task_revision import repair_exact_locations
from .task_batches import review_key
from .retrieval import HybridSearch


def task_id(group):
    return 'task_'+digest('|'.join(sorted(group['signal_ids'])))[:16]


def quarantine_unverified_facts(task,documents):
    """Withhold a failed fact, without rewriting its quote or fabricating proof."""
    from .schemas import TASK_FIELDS
    rejected=[]
    for field in TASK_FIELDS:
        values=task[field] if isinstance(task[field],list) else [task[field]]
        for index,fact in enumerate(values):
            if fact['status']=='UNKNOWN':continue
            probe={**task,field:[fact] if isinstance(task[field],list) else fact}
            issues=validate_tasks([probe],documents)[0]['fields'][field]['issues']
            if not issues:continue
            rejected.append({'field':field,'index':index,'original_fact':deepcopy(fact),'issues':issues})
            unknown={'value':'확인 필요','status':'UNKNOWN','evidence':[]}
            if isinstance(task[field],list):task[field][index]=unknown
            else:task[field]=unknown
    return rejected


def task_parts(groups,signals):
    parts={};members={};owners={}
    for group in groups:
        tid=task_id(group);local={}
        for sid in sorted(set(group['signal_ids'])):
            signal=signals[sid]
            summary={'activity':signal['activity']['value'],'trigger':signal['trigger']['value'],
                'department':signal.get('department'),'roles':signal.get('roles',[]),
                'outputs':[f['value'] for f in signal['outputs']]}
            key=digest(json.dumps(summary,ensure_ascii=False,sort_keys=True))
            local.setdefault(key,{'summary':summary,'ids':[]})['ids'].append(sid)
        members[tid]=[]
        for key,value in sorted(local.items()):
            pid='part_'+digest(tid+key)[:12]
            parts[pid]={'summary':value['summary'],'signal_ids':value['ids']}
            owners[pid]=tid;members[tid].append(pid)
    return parts,members,owners


def expand_plan(plan,groups,parts,members,limit):
    """Reject omitted/duplicated activities, foreign IDs and oversized rewrites."""
    known={task_id(g):g for g in groups};selected=set();new=[];seen_parts=set()
    if sum(len(r.groups) for r in plan.replacements)>limit:raise ValueError('Autonomous replacement group limit exceeded')
    for replacement in plan.replacements:
        ids=replacement.source_task_ids
        if not ids or len(ids)!=len(set(ids)) or not set(ids)<=set(known) or selected&set(ids):
            raise ValueError('Unknown or repeated source task in autonomous plan')
        expected={p for tid in ids for p in members[tid]};actual=[];expanded=[]
        for group in replacement.groups:
            if not group.part_ids or not set(group.part_ids)<=expected:raise ValueError('Unknown activity part in autonomous plan')
            actual.extend(group.part_ids)
            signals=sorted(sid for p in group.part_ids for sid in parts[p]['signal_ids'])
            expanded.append({'name':group.name,'signal_ids':signals,'merge_reason':group.reason})
        if set(actual)!=expected or len(actual)!=len(set(actual)) or seen_parts&set(actual):
            raise ValueError('Autonomous plan must preserve every activity exactly once')
        # Identical partitions require no paid definition regeneration.
        if {tuple(sorted(g['signal_ids'])) for g in expanded}=={tuple(sorted(known[t]['signal_ids'])) for t in ids}:continue
        selected.update(ids);seen_parts.update(actual);new.extend(expanded)
    target=[deepcopy(g) for g in groups if task_id(g) not in selected]+new
    all_ids=[sid for g in target for sid in g['signal_ids']]
    original=[sid for g in groups for sid in g['signal_ids']]
    if sorted(all_ids)!=sorted(original):raise ValueError('Autonomous plan changed the source activity coverage')
    return selected,new,target


def reorganize_tasks(pipeline,analyses,groups,signals,base_fingerprint):
    state=pipeline.state;docs={d.source_id:d for d in pipeline.store.documents()}
    max_groups=pipeline.s.integer('MAX_AUTONOMOUS_REPLACEMENT_GROUPS',3)
    def fingerprint():
        return digest(json.dumps([state['tasks'],state.get('task_groups'),signals,
            state.get('analysis_allowed_source_ids'),pipeline.messages('task_reorganization',{}),
            pipeline.s.model('analysis'),pipeline.s.get('OPENAI_REASONING_EFFORT')],ensure_ascii=False,sort_keys=True))
    if state.get('task_reorganization_completed_fingerprint')==fingerprint():return
    context=digest(json.dumps([base_fingerprint,signals,pipeline.messages('task_reorganization',{}),
        pipeline.s.model('analysis'),pipeline.s.get('OPENAI_REASONING_EFFORT')],ensure_ascii=False,sort_keys=True))
    rounds=state.get('task_reorganization_round_checkpoint',{})
    if rounds.get('context')!=context:
        # Earlier implementations already persisted adopted transactions. Reuse
        # that evidence when resuming an interrupted round, rather than starting
        # a fresh full loop allowance after every interruption.
        adopted=sum(bool(entry.get('adopted')) for entry in state.get('task_reorganization_history',[])) if not rounds and state.get('autonomous_portfolio',{}).get('base_fingerprint')==base_fingerprint else 0
        rounds={'context':context,'completed':adopted};state['task_reorganization_round_checkpoint']=rounds
    maximum=pipeline.s.integer('MAX_AUTONOMOUS_TASK_ROUNDS',2)
    if rounds['completed']>=maximum and state.get('pending_task_reorganization'):
        deferred=state.pop('pending_task_reorganization')
        state.setdefault('task_reorganization_history',[]).append({'at':now(),**deepcopy(deferred),
            'adopted':False,'reason':'Configured automatic review rounds completed; staged extra round retained as history'})
    for _ in range(rounds['completed'],maximum):
        current=state['task_groups'];parts,members,_=task_parts(current,signals)
        by_id={t['task_id']:t for t in state['tasks']}
        if set(members)!=set(by_id):
            pipeline.store.event('task_reorganization_deferred',{'reason':'Definitions pending for current task groups'})
            return
        key=fingerprint();pending=state.get('pending_task_reorganization')
        if not pending or pending.get('fingerprint')!=key:
            data={'max_replacement_groups':max_groups,'tasks':[]}
            for tid in sorted(by_id):
                task=by_id[tid]
                data['tasks'].append({'task_id':tid,'name':task['task_name']['value'],
                    'department':task.get('department_name'),'purpose':task['definition_and_purpose']['value'],
                    'parts':{p:parts[p]['summary'] for p in members[tid]}})
            plan=pipeline.ask('task_reorganization',data,TaskReorganization)
            selected,new,target=expand_plan(plan,current,parts,members,max_groups)
            if not selected:
                state.setdefault('task_reorganization_history',[]).append({'at':now(),'plan':plan.model_dump(),'changed':False})
                break
            pending={'fingerprint':key,'plan':plan.model_dump(),'selected':sorted(selected),
                'new_groups':new,'target_groups':target,'tasks':{},'reviews':{}}
            state['pending_task_reorganization']=pending;pipeline.save('TASK_REORGANIZATION')
        selected=set(pending['selected']);unchanged=[t for t in state['tasks'] if t['task_id'] not in selected]
        search=HybridSearch(pipeline.s,pipeline.store,state,pipeline.provider)
        for group in pending['new_groups']:
            tid=task_id(group)
            if tid not in pending['tasks']:
                local=compact_signals({sid:signals[sid] for sid in group['signal_ids']},force=True)
                data={'task_id':tid,'group':group,'signals':local,'organization':state['organization'],
                    'source_catalog':signal_source_catalog(local,docs),'known_task_ids':[t['task_id'] for t in unchanged],
                    'retrieved_evidence':compact_evidence(search.search(group['name'],embedding=False)),
                    'review_checklist':'Automatic split/merge/recombination. Use current source URLs, preserve uncertainty; distinguish company work from participant exercises.'}
                task=pipeline.ask('task_definition',data,TaskDefinition).model_dump();task['task_id']=tid
                repair_exact_locations(task,docs)
                rejected=quarantine_unverified_facts(task,list(docs.values()))
                if rejected:
                    state.setdefault('autonomous_definition_quarantine',[]).append({'task_id':tid,'at':now(),'facts':rejected})
                check=validate_tasks(unchanged+list(pending['tasks'].values())+[task],list(docs.values()))[-1]
                if check['metadata_issues'] or any(f['issues'] for f in check['fields'].values()):
                    raise ValueError('Automatic redefinition failed citation checks; previous portfolio retained')
                pending['tasks'][tid]=task;pipeline.save('TASK_REORGANIZATION')
            if tid not in pending['reviews']:
                task=pending['tasks'][tid];check=validate_tasks(unchanged+[task],list(docs.values()))[-1]
                review=pipeline.ask('evidence_validation',{'task':task,'original_evidence':citation_excerpts(task,docs),
                    'deterministic_checks':check},Review,role='validation')
                pending['reviews'][tid]=review.model_dump();pipeline.save('VALIDATING')
        if any(v['verdict'] in ('CONFLICT','UNSUPPORTED') for v in pending['reviews'].values()):
            state.setdefault('task_reorganization_history',[]).append({'at':now(),**deepcopy(pending),'adopted':False,
                'reason':'Independent review rejected replacement; previous definitions retained'})
            state.pop('pending_task_reorganization',None);break
        tasks=unchanged+list(pending['tasks'].values());checks=validate_tasks(tasks,list(docs.values()))
        if any(c['metadata_issues'] or any(f['issues'] for f in c['fields'].values()) for c in checks):
            raise ValueError('Automatic portfolio relationship check failed; previous portfolio retained')
        for task in state['tasks']:
            if task['task_id'] in selected:
                state.setdefault('task_history',[]).append({'at':now(),'task':task,
                    'review':state['reviews'].pop(task['task_id'],None),'reason':'Autonomous activity-level split/merge/recombination'})
                state.setdefault('review_fingerprints',{}).pop(task['task_id'],None)
        state['tasks']=tasks;state['reviews'].update(pending['reviews']);state['task_groups']=pending['target_groups']
        for task in pending['tasks'].values():
            check=next(c for c in checks if c['task_id']==task['task_id'])
            state['review_fingerprints'][task['task_id']]=review_key(pipeline,task,docs,check)[0]
        state['autonomous_portfolio']={'base_fingerprint':base_fingerprint,'groups':deepcopy(state['task_groups'])}
        state.setdefault('task_reorganization_history',[]).append({'at':now(),'plan':pending['plan'],'adopted':True,
            'replaced_tasks':pending['selected'],'result_task_ids':sorted(pending['tasks'])})
        rounds['completed']+=1
        state.pop('pending_task_reorganization',None);state['evidence_validation']=checks
        pipeline.save('TASK_REORGANIZATION')
    state['task_reorganization_completed_fingerprint']=fingerprint()
    pipeline.save('EXPORTING')
