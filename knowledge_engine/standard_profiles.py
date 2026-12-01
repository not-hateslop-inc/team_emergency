"""Cache extra standard-table fields separately from original eight-field definitions."""
import json
from copy import deepcopy
from .schemas import StandardTaskProfiles,StandardProfileReview,TASK_FIELDS
from .storage import digest,now
from .analysis import citation_excerpts,validate_tasks
from .task_revision import repair_exact_locations


def task_signature(task):
    return digest(json.dumps(task,ensure_ascii=False,sort_keys=True))


def fill_standard_profiles(pipeline):
    state=pipeline.state;docs={d.source_id:d for d in pipeline.store.documents()}
    profiles=state.setdefault('standard_task_profiles',{});pending=[]
    fields=('input_data','decision_criteria','exceptions','output_users','frequency','duration','source_materials')
    prompt=pipeline.messages('standard_task_profiles',{})
    for task in state['tasks']:
        evidence=citation_excerpts(task,docs)
        data={'task':task,'original_evidence':evidence}
        fingerprint=digest(json.dumps([data,prompt,pipeline.s.model('analysis'),
            pipeline.s.get('OPENAI_REASONING_EFFORT')],ensure_ascii=False,sort_keys=True))
        if profiles.get(task['task_id'],{}).get('fingerprint')!=fingerprint:pending.append((task,data,fingerprint))
    size=pipeline.s.integer('STANDARD_PROFILE_BATCH_SIZE',24)
    while pending:
        batch=[]
        while pending and len(batch)<size:
            trial=batch+[pending[0]]
            messages=pipeline.messages('standard_task_profiles',{'tasks':[data for _,data,_ in trial]})
            bound=len(json.dumps([messages,None,StandardTaskProfiles.model_json_schema()],ensure_ascii=False).encode())+2048
            if bound>230000:
                if batch:break
                raise ValueError('One standard task profile exceeds the bounded request size')
            batch.append(pending.pop(0))
        # One compact profile batch avoids a request per table cell. The larger
        # structured output is reserved against the same approved Run allowance.
        previous=pipeline.s.values.get('LLM_STRUCTURED_MAX_OUTPUT_TOKENS')
        pipeline.s.values['LLM_STRUCTURED_MAX_OUTPUT_TOKENS']=str(pipeline.s.integer('STANDARD_PROFILE_MAX_OUTPUT_TOKENS',16000))
        try:result=pipeline.ask('standard_task_profiles',{'tasks':[data for _,data,_ in batch]},StandardTaskProfiles)
        finally:
            if previous is None:pipeline.s.values.pop('LLM_STRUCTURED_MAX_OUTPUT_TOKENS',None)
            else:pipeline.s.values['LLM_STRUCTURED_MAX_OUTPUT_TOKENS']=previous
        by_id={p.task_id:p for p in result.profiles}
        if len(by_id)!=len(result.profiles) or set(by_id)!={t['task_id'] for t,_,_ in batch}:
            raise ValueError('Standard table profile IDs do not match requested tasks')
        checked=[]
        for task,_,fingerprint in batch:
            profile=by_id[task['task_id']].model_dump()
            repair_exact_locations(profile,docs)
            unknown={'value':'','status':'UNKNOWN','evidence':[]}
            proxy={field:dict(unknown) for field in TASK_FIELDS}
            proxy.update(task_id=task['task_id'],main_activities=[profile[f] for f in fields])
            check=validate_tasks([proxy],list(docs.values()))[0]
            if any(f['issues'] for f in check['fields'].values()):
                raise ValueError('Standard table profile failed exact source/quote checks')
            checked.append((task['task_id'],{'fingerprint':fingerprint,'task_signature':task_signature(task),
                'at':now(),'result':profile}))
        profiles.update(checked);pipeline.save('STANDARD_TASK_PROFILES')
    if pipeline.s.flag('ENABLE_STANDARD_PROFILE_REVIEW',True):review_standard_profiles(pipeline)


def review_standard_profiles(pipeline):
    state=pipeline.state;profiles=state.get('standard_task_profiles',{});pending=[]
    def fingerprint(task,value):
        return digest(json.dumps([task_signature(task),value,pipeline.messages('standard_profile_review',{}),
            pipeline.s.model('validation'),pipeline.s.get('OPENAI_REASONING_EFFORT')],ensure_ascii=False,sort_keys=True))
    for task in state['tasks']:
        profile=profiles.get(task['task_id'])
        if not profile:continue
        if profile.get('semantic_review_fingerprint')==fingerprint(task,profile['result']):continue
        pending.append({'task_id':task['task_id'],'task':{field:task[field] for field in TASK_FIELDS},'profile':profile['result']})
    # Source excerpts are represented by the already exact-checked citations;
    # one compact batch checks semantic fit across the standard-table fields.
    for start in range(0,len(pending),12):
        batch=pending[start:start+12]
        result=pipeline.ask('standard_profile_review',{'tasks':batch},StandardProfileReview,role='validation')
        findings={f.task_id:f for f in result.findings}
        if len(findings)!=len(result.findings) or set(findings)!={x['task_id'] for x in batch}:
            raise ValueError('Standard profile review IDs do not match requested tasks')
        for entry in batch:
            tid=entry['task_id'];finding=findings[tid];profile=profiles[tid]
            if finding.unsupported_fields:
                state.setdefault('standard_profile_history',[]).append({'at':now(),'task_id':tid,
                    'original_profile':deepcopy(profile['result']),'review':finding.model_dump()})
                for field in finding.unsupported_fields:profile['result'][field]={'value':'확인 필요','status':'UNKNOWN','evidence':[]}
            task=next(t for t in state['tasks'] if t['task_id']==tid)
            profile['semantic_review_fingerprint']=fingerprint(task,profile['result'])
            profile['semantic_review']=finding.model_dump()
        pipeline.save('STANDARD_TASK_PROFILES')
