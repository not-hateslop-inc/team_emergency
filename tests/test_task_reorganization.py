from copy import deepcopy
from types import SimpleNamespace
import pytest
from config import Settings
from knowledge_engine.storage import Store
from knowledge_engine.schemas import SourceDocument,Segment,TASK_FIELDS,TaskReorganization
from knowledge_engine.task_reorganization import task_id,task_parts,expand_plan,reorganize_tasks


def fixture(tmp_path,verdict='PARTIAL'):
    s=Settings(overrides={'SQLITE_PATH':str(tmp_path/'db'),'DATA_DIR':str(tmp_path/'data'),
        'OUTPUT_DIR':str(tmp_path/'out'),'MAX_AUTONOMOUS_TASK_ROUNDS':'2','ENABLE_STANDARD_PROFILE_REVIEW':'false'})
    store=Store(s,'automatic')
    store.put(SourceDocument(source_id='source',url='https://fixture.notion.site/'+'a'*32,platform='notion',
        metadata={'public':True},segments=[Segment(location='one',text='Observed common work')]))
    fact={'value':'Observed common work','status':'FACT','evidence':[{'source_id':'source','location':'one','quote':'Observed common work'}]}
    template={k:([deepcopy(fact)] if k in ('related_internal_data_and_policies','main_activities','procedure','deliverables_and_results') else deepcopy(fact)) for k in TASK_FIELDS}
    template.update(task_id='',department_name=None,owner_roles=[],collaborating_departments=[],task_category=None,
        classification_evidence=[],operational_status='OBSERVED',missing_information=[],unresolved_conflicts=[],
        approval_roles=[],review_roles=[],parent_task_id=None,related_task_ids=[])
    groups=[{'name':str(i),'signal_ids':[str(i*2),str(i*2+1)],'merge_reason':'Observed'} for i in range(3)]
    signals={str(i):{'task_hint':'Work','department':None,'roles':[],'activity':{**deepcopy(fact),'value':str(i)},
        'trigger':deepcopy(fact),'inputs_and_policies':[deepcopy(fact)],'procedure':[deepcopy(fact)],'outputs':[deepcopy(fact)]} for i in range(6)}
    tasks=[{**deepcopy(template),'task_id':task_id(g)} for g in groups]
    state={'tasks':tasks,'reviews':{},'review_fingerprints':{},'organization':{'company_name':None},'task_groups':groups}
    calls=[]
    def ask(purpose,data,schema,role='analysis'):
        calls.append(purpose)
        if purpose=='task_reorganization':
            if calls.count(purpose)>1:return schema.model_validate({'replacements':[],'unchanged_reason':'Already grouped'})
            a,b=data['tasks'][:2];ap=list(a['parts']);bp=list(b['parts'])
            return schema.model_validate({'replacements':[{'source_task_ids':[a['task_id'],b['task_id']],
                'groups':[{'name':'Recombined A','part_ids':[ap[0],bp[0]],'reason':'Common output'},
                          {'name':'Recombined B','part_ids':[ap[1],bp[1]],'reason':'Different trigger'}],
                'reason':'Split both tasks and recombine their parts'}],'unchanged_reason':''})
        if purpose=='task_definition':return schema.model_validate({**deepcopy(template),'task_id':data['task_id']})
        return schema.model_validate({'verdict':verdict,'field_findings':[],'conflicts':[],'missing_queries':[]})
    pipeline=SimpleNamespace(s=s,store=store,state=state,provider=None,ask=ask,save=lambda *a:None,
        messages=lambda purpose,data:[{'role':'system','content':purpose}])
    return pipeline,groups,signals,calls


def test_parts_can_split_two_original_tasks_and_recombine_without_losing_activities(tmp_path):
    pipeline,groups,signals,calls=fixture(tmp_path);original=deepcopy(pipeline.state['tasks'])
    reorganize_tasks(pipeline,[],groups,signals,'base')
    assert len(pipeline.state['tasks'])==3 and len(pipeline.state['task_history'])==2
    replaced={entry['task']['task_id'] for entry in pipeline.state['task_history']}
    assert all(task in pipeline.state['tasks'] for task in original if task['task_id'] not in replaced)
    assert sorted(s for g in pipeline.state['task_groups'] for s in g['signal_ids'])==list(signals)
    assert calls.count('task_definition')==2 and calls.count('evidence_validation')==2
    assert pipeline.state['autonomous_portfolio']['base_fingerprint']=='base'
    before=list(calls);reorganize_tasks(pipeline,[],pipeline.state['task_groups'],signals,'base')
    assert calls==before


def test_failed_independent_review_does_not_publish_partial_replacements(tmp_path):
    pipeline,groups,signals,calls=fixture(tmp_path,'CONFLICT');original=deepcopy(pipeline.state['tasks'])
    reorganize_tasks(pipeline,[],groups,signals,'base')
    assert pipeline.state['tasks']==original and pipeline.state['task_groups']==groups
    assert pipeline.state['task_reorganization_history'][-1]['adopted'] is False


def test_partition_rejects_omission_duplicate_or_foreign_part(tmp_path):
    pipeline,groups,signals,_=fixture(tmp_path);parts,members,_=task_parts(groups,signals)
    tid=task_id(groups[0]);ids=members[tid]
    for bad in ([ids[0]],[ids[0],ids[0]],ids+['invented']):
        plan=TaskReorganization.model_validate({'replacements':[{'source_task_ids':[tid],
            'groups':[{'name':'Invalid','part_ids':bad,'reason':''}],'reason':''}],'unchanged_reason':''})
        with pytest.raises(ValueError):expand_plan(plan,groups,parts,members,3)


def test_single_task_can_split_and_a_split_part_can_join_an_entire_other_task(tmp_path):
    _,groups,signals,_=fixture(tmp_path);parts,members,_=task_parts(groups,signals)
    first,second=task_id(groups[0]),task_id(groups[1]);a,b=members[first],members[second]
    split=TaskReorganization.model_validate({'replacements':[{'source_task_ids':[first],
        'groups':[{'name':'First part','part_ids':[a[0]],'reason':'Independent output'},
                  {'name':'Second part','part_ids':[a[1]],'reason':'Independent trigger'}],'reason':'Split'}],'unchanged_reason':''})
    selected,new,target=expand_plan(split,groups,parts,members,3)
    assert selected=={first} and len(new)==2 and len(target)==4
    combine=TaskReorganization.model_validate({'replacements':[{'source_task_ids':[first,second],
        'groups':[{'name':'Part plus whole','part_ids':[a[0]]+b,'reason':'Shared result'},
                  {'name':'Remaining part','part_ids':[a[1]],'reason':'Different result'}],'reason':'Split and combine'}],'unchanged_reason':''})
    selected,new,target=expand_plan(combine,groups,parts,members,3)
    assert len(new)==2 and len(new[0]['signal_ids'])==3


def test_budget_stop_keeps_current_definitions_and_resumes_staged_progress(tmp_path):
    from knowledge_engine.providers import BudgetStop
    pipeline,groups,signals,calls=fixture(tmp_path);original=deepcopy(pipeline.state['tasks']);ask=pipeline.ask
    def blocked(purpose,data,schema,role='analysis'):
        if purpose=='evidence_validation':raise BudgetStop('Token limit reached')
        return ask(purpose,data,schema,role)
    pipeline.ask=blocked
    with pytest.raises(BudgetStop):reorganize_tasks(pipeline,[],groups,signals,'base')
    assert pipeline.state['tasks']==original and len(pipeline.state['pending_task_reorganization']['tasks'])==1
    pipeline.ask=ask;reorganize_tasks(pipeline,[],groups,signals,'base')
    assert calls.count('task_reorganization')==2 and calls.count('task_definition')==2


def test_standard_table_profiles_cache_success_and_preserve_unknown_duration(tmp_path):
    from knowledge_engine.standard_profiles import fill_standard_profiles
    pipeline,_,_,_=fixture(tmp_path);calls=[]
    def ask(purpose,data,schema,role='analysis'):
        calls.append(purpose);result=[]
        for item in data['tasks']:
            task=item['task'];unknown={'value':'확인 필요','status':'UNKNOWN','evidence':[]}
            profile={key:deepcopy(unknown) for key in ('decision_criteria','exceptions','output_users','frequency','duration','source_materials')}
            profile.update(task_id=task['task_id'],input_data=deepcopy(task['task_name']))
            result.append(profile)
        return schema.model_validate({'profiles':result})
    pipeline.ask=ask;fill_standard_profiles(pipeline);fill_standard_profiles(pipeline)
    assert calls==['standard_task_profiles'] and len(pipeline.state['standard_task_profiles'])==3
    assert all(v['result']['duration']['status']=='UNKNOWN' for v in pipeline.state['standard_task_profiles'].values())


def test_standard_table_profiles_reject_invented_source_quote(tmp_path):
    from knowledge_engine.standard_profiles import fill_standard_profiles
    pipeline,_,_,_=fixture(tmp_path)
    def ask(purpose,data,schema,role='analysis'):
        bad={'value':'Invented','status':'FACT','evidence':[{'source_id':'source','location':'one','quote':'Not in original'}]}
        return schema.model_validate({'profiles':[dict(task_id=item['task']['task_id'],**{k:deepcopy(bad) for k in
            ('input_data','decision_criteria','exceptions','output_users','frequency','duration','source_materials')}) for item in data['tasks']]})
    pipeline.ask=ask
    with pytest.raises(ValueError,match='source/quote'):fill_standard_profiles(pipeline)
    assert pipeline.state['standard_task_profiles']=={}


def test_failed_fact_is_withheld_as_unknown_without_altering_quote_or_other_fields(tmp_path):
    from knowledge_engine.task_reorganization import quarantine_unverified_facts
    pipeline,_,_,_=fixture(tmp_path);task=deepcopy(pipeline.state['tasks'][0]);before=deepcopy(task)
    task['deliverables_and_results'][0]['evidence'][0]['quote']='Invented extra word'
    rejected=quarantine_unverified_facts(task,pipeline.store.documents())
    assert len(rejected)==1 and rejected[0]['original_fact']['evidence'][0]['quote']=='Invented extra word'
    assert task['deliverables_and_results'][0]['status']=='UNKNOWN'
    assert task['procedure']==before['procedure'] and task['task_name']==before['task_name']


def test_new_activity_candidates_are_gated_once_and_added_without_replacing_existing_tasks(tmp_path):
    from knowledge_engine.analysis import analysis_chunks
    from knowledge_engine.cached_synthesis import include_incremental_candidates
    pipeline,groups,signals,_=fixture(tmp_path);doc=pipeline.store.documents()[0]
    doc.access_status='FETCHED';pipeline.store.put(doc)
    chunk=next(analysis_chunks(doc,pipeline.s,{}));original=deepcopy(pipeline.state['tasks']);calls=[]
    pipeline.state['analyses']={chunk['chunk_id']:{'chunk':chunk['chunk_id'],'source_id':doc.source_id,
        'result':{'summary':'Actual work','task_signals':[signals['0']]}}}
    def ask(purpose,data,schema,role='analysis'):
        calls.append(purpose)
        return schema.model_validate({'decisions':[{'group_id':data['groups'][0]['group_id'],'decision':'DEFINE',
            'reason':'Actual work','evidence':signals['0']['activity']['evidence']}]})
    pipeline.ask=ask
    include_incremental_candidates(pipeline,['source']);include_incremental_candidates(pipeline,['source'])
    assert calls==['task_candidate_review'] and len(pipeline.state['task_portfolio_seed_groups'])==4
    assert pipeline.state['tasks']==original


def test_standard_table_profile_batches_respect_serialized_input_limit(tmp_path):
    import json
    from knowledge_engine.standard_profiles import fill_standard_profiles
    pipeline,_,_,_=fixture(tmp_path);sizes=[]
    for task in pipeline.state['tasks']:task['definition_and_purpose']['value']='x'*140000
    pipeline.messages=lambda purpose,data:[{'role':'user','content':json.dumps(data)}]
    def ask(purpose,data,schema,role='analysis'):
        sizes.append(len(json.dumps(pipeline.messages(purpose,data)).encode()))
        unknown={'value':'확인 필요','status':'UNKNOWN','evidence':[]}
        return schema.model_validate({'profiles':[dict(task_id=item['task']['task_id'],**{key:deepcopy(unknown) for key in
            ('input_data','decision_criteria','exceptions','output_users','frequency','duration','source_materials')}) for item in data['tasks']]})
    pipeline.ask=ask;fill_standard_profiles(pipeline)
    assert len(sizes)==3 and max(sizes)<230000


def test_standard_table_review_withholds_contextually_unsupported_output_user_and_caches(tmp_path):
    from knowledge_engine.standard_profiles import review_standard_profiles
    pipeline,_,_,_=fixture(tmp_path);calls=[]
    fact=deepcopy(pipeline.state['tasks'][0]['task_name'])
    pipeline.state['standard_task_profiles']={task['task_id']:{'result':{'output_users':deepcopy(fact)}} for task in pipeline.state['tasks']}
    def ask(purpose,data,schema,role='analysis'):
        calls.append(purpose)
        return schema.model_validate({'findings':[{'task_id':item['task_id'],'unsupported_fields':['output_users'],
            'reason':'Mentioned in nearby text, not a user of this task output'} for item in data['tasks']]})
    pipeline.ask=ask;review_standard_profiles(pipeline);review_standard_profiles(pipeline)
    assert calls==['standard_profile_review'] and len(pipeline.state['standard_profile_history'])==3
    assert all(p['result']['output_users']['status']=='UNKNOWN' for p in pipeline.state['standard_task_profiles'].values())
