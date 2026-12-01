from copy import deepcopy
from types import SimpleNamespace
import pytest
from config import Settings
from knowledge_engine.schemas import SourceDocument,Segment,TaskDefinition,TASK_FIELDS
from knowledge_engine.storage import Store
from knowledge_engine.task_revision import redefine_selected


def setup(tmp_path,bad=False):
    s=Settings(overrides={'SQLITE_PATH':str(tmp_path/'db'),'DATA_DIR':str(tmp_path/'data'),'OUTPUT_DIR':str(tmp_path/'out'),
        'ENABLE_AUTONOMOUS_TASK_REORGANIZATION':'false','ENABLE_STANDARD_TASK_PROFILES':'false'})
    store=Store(s,'revision');doc=SourceDocument(source_id='source',platform='notion',url='https://fixture.notion.site/'+'a'*32,
        metadata={'public':True,'analysis_scope':{'included':True}},access_status='FETCHED',segments=[Segment(location='one',text='Observed common work')])
    store.put(doc);citation={'source_id':'source','location':'one','quote':'Observed common work'}
    fact={'value':'Common work','status':'FACT','evidence':[citation]}
    task={k:([deepcopy(fact)] if k in ('related_internal_data_and_policies','main_activities','procedure','deliverables_and_results') else deepcopy(fact)) for k in TASK_FIELDS}
    task.update(task_id='first',department_name=None,owner_roles=[],collaborating_departments=[],task_category=None,
        classification_evidence=[],operational_status='OBSERVED',missing_information=[],unresolved_conflicts=[],
        approval_roles=[],review_roles=[],parent_task_id=None,related_task_ids=[])
    other={**deepcopy(task),'task_id':'second'}
    state={'tasks':[task,other],'reviews':{},'organization':None};reviews=[]
    def ask(purpose,data,schema):
        assert purpose=='task_revision' and len(data['selected_tasks'])==2
        result=deepcopy(task);result['task_id']=data['task_id']
        if bad:result['task_name']['evidence'][0]['quote']='Invented proof'
        return schema.model_validate(result)
    pipeline=SimpleNamespace(state=state,store=store,s=s,ask=ask,save=lambda *a:None,provider=None,
        review_task=lambda task,*a:reviews.append(task['task_id']))
    return pipeline,reviews


def test_explicit_merge_preserves_old_definitions_and_reviews_new_one(tmp_path):
    pipeline,reviews=setup(tmp_path)
    redefine_selected(pipeline,['first','second'],'Combine repeated work')
    assert len(pipeline.state['tasks'])==1 and len(pipeline.state['task_history'])==2
    assert reviews==[pipeline.state['tasks'][0]['task_id']]
    assert pipeline.state['task_revisions'][0]['source_task_ids']==['first','second']


def test_invalid_redefinition_preserves_current_tasks(tmp_path):
    pipeline,_=setup(tmp_path,True);before=deepcopy(pipeline.state['tasks'])
    with pytest.raises(ValueError,match='deterministic'):redefine_selected(pipeline,['first','second'],'Combine')
    assert pipeline.state['tasks']==before and 'task_history' not in pipeline.state


def test_legacy_string_scope_keeps_saved_evidence_and_explicit_exclusion_blocks_it(tmp_path):
    from knowledge_engine.analysis import validate_tasks,citation_excerpts,signal_source_catalog
    from knowledge_engine.retrieval import chunks
    from knowledge_engine.graph import build_graph
    pipeline,_=setup(tmp_path);doc=pipeline.store.documents()[0]
    doc.metadata['analysis_scope']='public_sanitized_excerpt'
    task=pipeline.state['tasks'][0];docs={doc.source_id:doc}
    assert not validate_tasks([task],[doc])[0]['fields']['task_name']['issues']
    assert citation_excerpts(task,docs) and signal_source_catalog(task,docs)
    assert list(chunks(doc,pipeline.s)) and doc.source_id in {n['id'] for n in build_graph([doc],{})['nodes']}
    doc.metadata['analysis_scope']={'included':False}
    assert validate_tasks([task],[doc])[0]['fields']['task_name']['issues']==['unknown_source_or_location']
    assert not citation_excerpts(task,docs) and not signal_source_catalog(task,docs)
    assert not list(chunks(doc,pipeline.s))
    assert doc.source_id not in {n['id'] for n in build_graph([doc],{})['nodes']}


def test_typo_location_repaired_only_by_exact_quote_in_same_permitted_source(tmp_path):
    from knowledge_engine.task_revision import repair_exact_locations
    pipeline,_=setup(tmp_path);task=deepcopy(pipeline.state['tasks'][0]);task['task_name']['evidence'][0]['location']='typo'
    docs={d.source_id:d for d in pipeline.store.documents()}
    repairs=repair_exact_locations(task,docs)
    assert repairs and task['task_name']['evidence'][0]['location']=='one'
    task['task_name']['evidence'][0].update(location='typo',quote='Invented proof')
    assert repair_exact_locations(task,docs)==[]
    task['task_name']['evidence'][0]['quote']='Observed common work';docs['source'].metadata['analysis_locations']=[]
    assert repair_exact_locations(task,docs)==[]


def test_definition_batches_review_each_task_and_resume_without_new_calls(tmp_path):
    import json
    from knowledge_engine.task_batches import define_in_batches
    from knowledge_engine.schemas import Review
    pipeline,_=setup(tmp_path);template=deepcopy(pipeline.state['tasks'][0])
    pipeline.state.update(tasks=[],root_url='https://fixture.notion.site/'+'a'*32)
    fact=template['task_name'];pipeline.state['organization']={'company_name':None,'purpose':fact,'departments':[]}
    pipeline.messages=lambda purpose,data:[{'role':'user','content':json.dumps(data)}]
    calls=[]
    def many(messages,schema,role,purpose):
        calls.append((purpose,len(messages)))
        for i,message in enumerate(messages):
            data=json.loads(message[0]['content'])
            if purpose=='task_definition':
                assert data['source_catalog']==[{'source_id':'source','title':'','url':'https://fixture.notion.site/'+'a'*32}]
                value={**deepcopy(template),'task_id':data['task_id']}
            else:value={'verdict':'SUPPORTED','field_findings':TASK_FIELDS,'conflicts':[],'missing_queries':[]}
            yield i,schema.model_validate(value),None
    pipeline.provider=SimpleNamespace(structured_many=many)
    signals={str(i):{'task_hint':'Common work','department':None,'roles':[],'activity':fact,'trigger':fact,
        'procedure':[fact],'outputs':[fact],'inputs_and_policies':[fact]} for i in range(4)}
    groups=[{'name':'Common work','signal_ids':[key],'merge_reason':'Observed'} for key in signals]
    define_in_batches(pipeline,[],groups,signals)
    assert len(pipeline.state['tasks'])==4 and len(pipeline.state['reviews'])==4
    assert ('task_definition',3) in calls and ('evidence_validation',3) in calls
    previous=deepcopy(calls);define_in_batches(pipeline,[],groups,signals)
    assert calls==previous
    ids=[t['task_id'] for t in pipeline.state['tasks'][:2]]
    pipeline.ask=lambda purpose,data,schema:schema.model_validate({**deepcopy(template),'task_id':data['task_id']})
    redefine_selected(pipeline,ids,'Combine equivalent work')
    define_in_batches(pipeline,[],groups,signals)
    assert len(pipeline.state['tasks'])==3
    assert [c for c in calls if c[0]=='task_definition']==[c for c in previous if c[0]=='task_definition']


def test_portfolio_resume_ignores_scope_timestamp_and_keeps_applied_definitions(tmp_path):
    import json
    from knowledge_engine.task_refinement import refine_portfolio
    from knowledge_engine.storage import digest
    from knowledge_engine.analysis import AnalysisPipeline
    pipeline,_=setup(tmp_path);fact=pipeline.state['tasks'][0]['task_name'];calls=[]
    pipeline.state.update(root_url='https://fixture.notion.site/'+'a'*32,analysis_scope={'at':'first','max_notion_depth':3},
        analysis_allowed_source_ids=['source'],organization={'company_name':None,'purpose':fact,'departments':[]},
        scoped_organization_fingerprint=digest(json.dumps([],ensure_ascii=False,sort_keys=True)))
    groups=[{'name':'Common work','signal_ids':[str(i)],'merge_reason':'Observed'} for i in range(2)]
    signals={str(i):{'task_hint':'Common work','department':None,'roles':[],'activity':fact,'trigger':fact,
        'procedure':[fact],'outputs':[fact],'inputs_and_policies':[fact]} for i in range(2)}
    pipeline.state['task_groups']=groups
    pipeline.messages=lambda purpose,data:AnalysisPipeline.messages(None,purpose,data)
    def ask(purpose,data,schema):
        calls.append(purpose)
        return schema.model_validate({'groups':[{'name':'Combined work','signal_ids':list(data['candidates']),'merge_reason':'Shared purpose'}],
            'excluded_signal_ids':[],'exclusion_reason':''})
    pipeline.ask=ask
    def define(*args):
        if not pipeline.state['tasks']:pipeline.state['tasks'].append({'task_id':'kept'})
    pipeline.define_tasks=define
    refine_portfolio(pipeline,[],groups,signals)
    pipeline.state['analysis_scope']['at']='later'
    refine_portfolio(pipeline,[],groups,signals)
    assert calls==['task_portfolio_refinement'] and pipeline.state['tasks']==[{'task_id':'kept'}]
