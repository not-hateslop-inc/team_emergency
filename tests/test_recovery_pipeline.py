"""Offline integration cases. These do not claim live workspace authorization."""
import copy
import json
from types import SimpleNamespace
import pytest
from config import Settings
from knowledge_engine.storage import Store
from knowledge_engine.schemas import SourceDocument,Segment,TASK_FIELDS,TaskPatch
from knowledge_engine.security import ScopePolicy,FetchError,source_key
from knowledge_engine.discovery import DiscoveryController


@pytest.fixture
def ctx(tmp_path):
    s=Settings(overrides={'SQLITE_PATH':str(tmp_path/'db.sqlite'),'DATA_DIR':str(tmp_path/'data'),
        'OUTPUT_DIR':str(tmp_path/'outputs'),'ALLOW_EXTERNAL_LLM_PROCESSING':'false'})
    store=Store(s,'fixture');root='https://fixture.notion.site/'+'a'*32
    state={'run_id':'fixture','root_url':root,'queue':[],'visited':[],'edges':[],'references':[],
           'analyses':{},'limitations':[],'tasks':[],'reviews':{},'organization':None}
    scope=ScopePolicy(root)
    discovery=DiscoveryController(s,store,state,scope,None)
    return s,store,state,scope,discovery


def test_same_run_has_exclusive_os_lock(tmp_path):
    from knowledge_engine.run_lock import RunLock,RunBusy
    first=RunLock(tmp_path/'run.lock').acquire()
    try:
        with pytest.raises(RunBusy):RunLock(tmp_path/'run.lock').acquire()
    finally:first.release()
    second=RunLock(tmp_path/'run.lock').acquire();second.release()


def test_different_views_share_identity_keep_observations(ctx):
    _,_,state,scope,d=ctx
    a='https://fixture.notion.site/'+'b'*32+'?v=first'
    b=a.replace('first','second')
    d.enqueue(a,scope.root);d.enqueue(b,scope.root)
    assert len(state['queue'])==1
    assert {x['url'] for x in scope.grants[source_key(a)]['observations']}=={a,b}
    assert state['queue'][0]['observations'][0]['url']==b


def test_notion_modal_record_url_identifies_the_record(ctx):
    from knowledge_engine.security import notion_id,canonical
    _,_,_,scope,_=ctx;record='b'*32
    url=scope.root+'?v=observed&p='+record+'&pm=s'
    assert notion_id(url)==record and source_key(url)=='notion_'+record
    assert 'p='+record in canonical(url) and 'pm=' not in canonical(url)


def test_drive_folder_pagination_is_scoped_and_does_not_claim_child_bodies(ctx):
    from knowledge_engine.connectors import GoogleConnector
    s,_,_,_,_=ctx;calls=[]
    class HTTP:
        def request(self,method,url,**kwargs):
            calls.append((method,url,copy.deepcopy(kwargs)))
            assert method=='GET' and kwargs['params']['q']=="'folder' in parents and trashed = false"
            cursor=kwargs['params'].get('pageToken')
            value={'files':[{'id':'doc' if not cursor else 'sheet','name':'Visible metadata',
                'mimeType':'application/vnd.google-apps.document' if not cursor else 'application/vnd.google-apps.spreadsheet'}]}
            if not cursor:value['nextPageToken']='next'
            return SimpleNamespace(json=lambda:value)
    connector=GoogleConnector(s,HTTP());connector.auth_headers=lambda scopes=None:{'Authorization':'Bearer fixture'}
    doc=connector.drive('https://drive.google.com/drive/folders/folder')
    assert len(calls)==2 and len(doc.outgoing_links)==2 and not doc.metadata['public']
    assert doc.metadata['completeness']['scope']=='authorized_immediate_folder_listing'
    assert not doc.metadata['completeness']['child_bodies_verified']


def test_external_sdk_reference_does_not_enumerate_repository_tree(ctx):
    import base64
    from knowledge_engine.connectors import ConnectorRouter,company_github_owners
    s,store,_,scope,_=ctx
    scope.grant_link(scope.root,'https://github.com/observed-company')
    assert company_github_owners(scope)=={'observed-company'}
    url='https://github.com/external-vendor/sdk';scope.grant_link(scope.root,url)
    connector=ConnectorRouter(s,scope,store);calls=[]
    class HTTP:
        def request(self,method,url,**kwargs):
            calls.append(url)
            return SimpleNamespace(json=lambda:{'path':'README.md','sha':'fixture-blob',
                'content':base64.b64encode(b'External SDK documentation').decode()})
    connector.http=HTTP()
    try:doc=connector.github(url)
    finally:connector.close()
    assert calls==['https://api.github.com/repos/external-vendor/sdk/readme']
    assert doc.analysis_status=='EXCLUDED_EXTERNAL_REFERENCE' and doc.outgoing_links==[]
    assert doc.metadata['requested_resource_body_verified']
    calls.clear()
    deep=url+'/blob/main/other.md';scope.grant_link(scope.root,deep)
    connector=ConnectorRouter(s,scope,store);connector.http=HTTP()
    try:linked=connector.github(deep)
    finally:connector.close()
    assert len(calls)==1 and not linked.metadata['requested_resource_body_verified']
    assert linked.processing_status=='PARTIAL'


def test_cached_synthesis_rechecks_current_authorized_quotes_without_reanalysis(ctx):
    from knowledge_engine.cached_synthesis import cached_candidates
    from knowledge_engine.storage import digest
    s,store,state,_,_=ctx
    doc=SourceDocument(source_id='policy',platform='notion',url='https://fixture.notion.site/'+'b'*32,
        access_status='FETCHED',analysis_status='PARTIAL',metadata={'public':True,'analysis_locations':['block']},
        segments=[Segment(location='block',text='Current approved policy')])
    store.put(doc)
    citation={'source_id':'policy','location':'block','quote':'approved policy'}
    fact={'value':'Current policy','status':'FACT','evidence':[citation]}
    stale={'value':'Outdated claim','status':'FACT','evidence':[{**citation,'quote':'removed content'}]}
    state['analyses']={'chunk':{'source_id':'policy','chunk':'chunk','result':{'task_signals':[
        {'task_hint':'Apply policy','department':None,'activity':fact,'trigger':stale}]}}}
    group={'name':'Apply policy','signal_ids':['chunk:0'],'merge_reason':'Observed policy'}
    tid='task_'+digest('chunk:0')[:16]
    state['task_groups']=[group];state['task_candidate_reviews']={tid:{'decision':'DEFINE','evidence':[citation]}}
    before=copy.deepcopy(state)
    _,groups,signals,scope=cached_candidates(s,store,state)
    assert groups==[group] and signals['chunk:0']['trigger']['status']=='UNKNOWN'
    assert signals['chunk:0']['trigger']['evidence']==[] and state==before
    assert next(d for d in store.documents() if d.source_id=='policy').analysis_status=='PARTIAL' and not scope['new_document_extraction']
    doc.metadata['analysis_locations']=[];store.put(doc)
    assert cached_candidates(s,store,state)[1]==[]


def test_mcp_saved_view_query_pages_without_sql_or_body_completeness(ctx):
    import asyncio
    from knowledge_engine.mcp_connector import NotionMCPConnector
    s,store,_,scope,_=ctx;connector=NotionMCPConnector(s,scope,store);calls=[]
    class Session:
        async def call_tool(self,name,arguments):
            calls.append(arguments)
            assert arguments['data']['mode']=='view' and 'query' not in arguments['data']
            cursor=arguments['data'].get('start_cursor')
            value={'rows':[{'url':'https://fixture.notion.site/'+('b'*32 if not cursor else 'c'*32)}],
                'has_more':not bool(cursor),'next_cursor':'next' if not cursor else None}
            return SimpleNamespace(isError=False,model_dump=lambda **kw:{'structuredContent':value})
    result=asyncio.run(connector.query_view(Session(),'query-data-sources','view://'+'d'*36))
    assert len(calls)==2 and len(result['rows'])==2
    assert result['status']=='VISIBLE_VIEW_LISTING_COMPLETE' and not result['record_bodies_verified']


def test_semantic_discovery_reuses_split_chunk_references(ctx):
    from knowledge_engine.analysis import analysis_chunks
    from knowledge_engine.retrieval import chunks
    s,store,state,scope,discovery=ctx
    doc=SourceDocument(source_id=source_key(scope.root),url=scope.root,platform='notion',access_status='FETCHED',
        content_hash='fixture',metadata={'public':True},segments=[Segment(location='block:one',text='x'*3000)])
    state['analysis_splits']=[c['chunk_id'] for c in chunks(doc,s)]
    for chunk in analysis_chunks(doc,s,state):
        state['analyses'][chunk['chunk_id']]={'result':{'summary':'observed','semantic_references':[]}}
    class NoCalls:
        def structured_generate(self,*a,**kw):raise AssertionError('Split extraction already exists')
    discovery.provider=NoCalls();discovery.semantic(doc)
    assert len(state['semantic_done'])==len(list(analysis_chunks(doc,s,state)))
    assert len(store.events('semantic_analysis_reused'))==len(state['semantic_done'])


def test_unanalyzed_documents_do_not_trigger_duplicate_semantic_extraction(ctx):
    _,store,state,scope,discovery=ctx
    class NoCalls:
        def structured_generate(self,*a,**kw):raise AssertionError('Unprocessed documents must await extraction')
    discovery.provider=NoCalls()
    doc=SourceDocument(source_id=source_key(scope.root),url=scope.root,platform='notion',access_status='FETCHED',
        content_hash='fixture',metadata={'public':True},segments=[Segment(location='block:one',text='Observed text')])
    discovery.semantic(doc)
    assert store.events('semantic_deferred') and not state['references'] and not state.get('semantic_done')


def test_hierarchical_task_clustering_preserves_all_provenance_and_exclusions(ctx):
    from knowledge_engine.analysis import AnalysisPipeline
    from knowledge_engine.schemas import TaskGroups
    s,store,state,_,discovery=ctx
    pipeline=AnalysisPipeline(s,store,state,None,discovery)
    sizes=[]
    def ask(prompt,data,schema,**kwargs):
        keys=list(data['new_signals']);sizes.append(len(keys))
        excluded=[k for k in keys if k=='s00']
        return TaskGroups(groups=[{'name':'Shared observed workflow','signal_ids':[k for k in keys if k not in excluded],'merge_reason':'Same purpose'}],
            excluded_signal_ids=excluded,exclusion_reason='Educational example only' if excluded else '')
    pipeline.ask=ask
    signals={f's{i:02}':{'task_hint':'Observed workflow'} for i in range(65)}
    result=pipeline.cluster_signals(signals,{k:{'source_id':k,'document_category':'meeting'} for k in signals})
    assigned={sid for group in result for sid in group['signal_ids']}
    excluded={sid for entry in state['task_signal_exclusions'] for sid in entry['signal_ids']}
    assert assigned==set(signals)-{'s00'} and excluded=={'s00'}
    assert max(sizes)<=20 and len(result)==1 and not state['unassigned_task_signals']
    state['task_groups']=result
    before=len(sizes)
    assert pipeline.cluster_signals(signals,{k:{'source_id':k,'document_category':'meeting'} for k in signals})==result
    assert len(sizes)==before
    signals['new']={'task_hint':'Observed workflow'}
    expanded=pipeline.cluster_signals(signals,{k:{'source_id':k,'document_category':'meeting'} for k in signals})
    assert sizes[-1]==2  # One previous group and only the new signal.
    assert {sid for group in expanded for sid in group['signal_ids']}==set(signals)-{'s00'}


def test_saved_corpus_pipeline_integrates_extraction_tasks_review_and_export(ctx):
    from knowledge_engine.analysis import AnalysisPipeline
    from knowledge_engine.export import export_run
    s,store,state,scope,discovery=ctx
    state.update(status='PARTIAL',phase='INITIALIZED')
    doc=SourceDocument(source_id=source_key(scope.root),url=scope.root,platform='notion',title='Observed policy',
        raw_content='Original policy',normalized_content='Original policy',access_status='FETCHED',
        metadata={'public':True},content_hash='fixture',segments=[Segment(location='block:one',text='Original policy')])
    store.put(doc)
    cite={'source_id':doc.source_id,'location':'block:one','quote':'Original policy'}
    fact={'value':'Observed workflow','status':'FACT','evidence':[cite]}
    signal={'task_hint':'Observed workflow','department':None,'roles':[],'activity':fact,'trigger':fact,
        'inputs_and_policies':[fact],'procedure':[fact],'outputs':[fact],'operational_status':'OBSERVED'}
    calls=[]
    class Provider:
        def structured_generate(self,messages,schema,role='analysis',purpose=None):
            calls.append(purpose);data=json.loads(messages[-1]['content'])
            responses={
                'document_analysis':{'summary':'Observed policy','document_category':'policy','department_candidates':[],
                    'role_candidates':[],'task_signals':[signal],'semantic_references':[],'missing_information':[]},
                'organization_analysis':{'company_name':None,'purpose':fact,'departments':[],'missing_information':[]},
                'evidence_validation':{'verdict':'SUPPORTED','field_findings':TASK_FIELDS,'conflicts':[],'missing_queries':[]},
                'inventory_review':{'possible_duplicates':[],'uncovered_source_ids':[],'classification_findings':[],'missing_queries':[]}}
            if purpose=='task_clustering':value={'groups':[{'name':'Observed workflow','signal_ids':list(data['new_signals']),'merge_reason':'Observed policy'}],
                'excluded_signal_ids':[],'exclusion_reason':''}
            elif purpose=='task_definition':
                value={k:([fact] if k in ('related_internal_data_and_policies','main_activities','procedure','deliverables_and_results') else fact) for k in TASK_FIELDS}
                value.update(task_id=data['task_id'],department_name=None,owner_roles=[],collaborating_departments=[],
                    task_category='operations',classification_evidence=[],operational_status='OBSERVED',missing_information=[],
                    unresolved_conflicts=[],approval_roles=[],review_roles=[],parent_task_id=None,related_task_ids=[])
            else:value=responses[purpose]
            return schema.model_validate(value)
        def embed(self,texts):return [[1.,0.] for _ in texts]
    provider=Provider();discovery.provider=provider;pipeline=AnalysisPipeline(s,store,state,provider,discovery)
    pipeline.run(extract_only=True);discovery.semantic(doc);pipeline.run();export_run(s,store,state)
    assert calls.count('document_analysis')==1 and calls.count('task_definition')==1 and calls.count('evidence_validation')==1
    assert len(state['tasks'])==1 and state['reviews'][state['tasks'][0]['task_id']]['verdict']=='SUPPORTED'
    assert all(not f['issues'] for f in state['evidence_validation'][0]['fields'].values())
    inventory=json.loads((s.path('OUTPUT_DIR','./outputs')/'fixture'/'task_definitions.json').read_text(encoding='utf-8'))
    assert all(k in inventory['data'][0] for k in TASK_FIELDS)


def test_clustering_resumes_successful_batches_without_model_calls(ctx):
    from knowledge_engine.analysis import AnalysisPipeline
    from knowledge_engine.schemas import TaskGroups
    s,store,state,_,discovery=ctx
    pipeline=AnalysisPipeline(s,store,state,None,discovery);calls=[]
    def ask(purpose,data,schema,**kwargs):
        keys=list(data['new_signals']);calls.append(keys)
        if len(calls)==2:raise RuntimeError('Interrupted before second batch response')
        return TaskGroups(groups=[{'name':'Observed work','signal_ids':keys,'merge_reason':'Observed shared purpose'}],excluded_signal_ids=[],exclusion_reason='')
    pipeline.ask=ask
    signals={f's{i:02}':{'task_hint':'Observed workflow'} for i in range(21)}
    contexts={k:{'source_id':k,'document_category':'meeting'} for k in signals}
    with pytest.raises(RuntimeError):pipeline.cluster_signals(signals,contexts)
    assert len(state['task_clustering_batches'])==1
    def continue_ask(purpose,data,schema,**kwargs):
        keys=list(data['new_signals']);calls.append(keys)
        return TaskGroups(groups=[{'name':'Observed work','signal_ids':keys,'merge_reason':'Observed shared purpose'}],excluded_signal_ids=[],exclusion_reason='')
    pipeline.ask=continue_ask
    result=pipeline.cluster_signals(signals,contexts)
    assert calls.count([f's{i:02}' for i in range(20)])==1
    assert {sid for g in result for sid in g['signal_ids']}==set(signals)


def test_reference_resolution_reuses_unchanged_corpus_and_refreshes_on_change(ctx,monkeypatch):
    from knowledge_engine import references
    _,_,state,scope,_=ctx
    doc=SourceDocument(source_id='one',url=scope.root,title='Observed session',platform='notion',
        content_hash='v1',access_status='FETCHED',metadata={'public':True},
        normalized_content='EDU-2025-H2-01',segments=[Segment(location='one',text='EDU-2025-H2-01')])
    state['references']=[{'candidate_title':'Observed session','identifiers':['EDU-2025-H2-01']}]
    original=references.re.findall;calls=[]
    def count(*args,**kwargs):calls.append(1);return original(*args,**kwargs)
    monkeypatch.setattr(references.re,'findall',count)
    references.resolve_references(state,[doc]);first=len(calls)
    references.resolve_references(state,[doc])
    assert first==1 and len(calls)==first and state['references'][0]['evidence_status']=='RESOLVED'
    doc.content_hash='v2';doc.title='Changed session';doc.normalized_content='No matching identifier'
    references.resolve_references(state,[doc])
    assert len(calls)==first+1 and state['references'][0]['evidence_status']=='NOT_FOUND'


def test_embedding_index_is_lazy_and_explicit_fallback_remains_available(ctx):
    from knowledge_engine.retrieval import HybridSearch
    s,store,state,scope,_=ctx;calls=[]
    doc=SourceDocument(source_id='one',url=scope.root,title='Observed policy',platform='notion',access_status='FETCHED',
        metadata={'public':True},segments=[Segment(location='one',text='Observed policy')])
    store.put(doc)
    class Provider:
        def embed(self,texts):calls.append(texts);return [[1.,0.] for _ in texts]
    search=HybridSearch(s,store,state,Provider())
    assert search.search('Observed policy',embedding=False) and not calls
    assert search.search('Semantically unrelated wording',embedding=True)
    assert len(calls)==2  # One corpus batch and one query, only after explicit fallback.


def test_exact_public_copy_reuses_analysis_only_with_valid_rebased_citations(ctx):
    from knowledge_engine.analysis_reuse import reuse_identical_analyses
    from knowledge_engine.analysis import analysis_chunks,document_analysis_spec
    s,store,state,scope,_=ctx
    original=SourceDocument(source_id='original',url=scope.root,platform='notion',title='Same policy',content_hash='old',
        access_status='FETCHED',metadata={'public':True},segments=[Segment(location='block:old',text='Exact observed policy')])
    target=original.model_copy(deep=True);target.source_id='target';target.url=scope.root+'?copy=1';target.content_hash='new';target.segments[0].location='block:new'
    changed=target.model_copy(deep=True);changed.source_id='changed';changed.segments[0].text+=' Changed'
    for doc in [original,target,changed]:store.put(doc)
    chunk=next(analysis_chunks(original,s,state));fingerprint,version,_=document_analysis_spec(chunk,s,state)
    fact={'value':'Observed policy','status':'FACT','evidence':[{'source_id':'original','location':'block:old','quote':'Exact observed policy'}]}
    state['analyses'][chunk['chunk_id']]={'source_id':'original','chunk':chunk['chunk_id'],'fingerprint':fingerprint,
        'prompt_version':version,'result':{'summary':'Observed policy','document_category':'policy','department_candidates':[fact],
            'role_candidates':[],'task_signals':[],'semantic_references':[],'missing_information':[]}}
    result=reuse_identical_analyses(s,store,state)
    copied=next(a for a in state['analyses'].values() if a['source_id']=='target')
    cite=copied['result']['department_candidates'][0]['evidence'][0]
    assert result['reused_chunks']==1 and result['paid_calls']==0
    assert cite=={'source_id':'target','location':'block:new','quote':'Exact observed policy'}
    assert not any(a['source_id']=='changed' for a in state['analyses'].values())
    del state['analyses'][copied['chunk']]
    state['analyses'][chunk['chunk_id']]['result']['department_candidates'][0]['evidence'][0]['quote']='Invented quote'
    assert reuse_identical_analyses(s,store,state)['reused_chunks']==0


def test_collection_status_change_reuses_content_but_prompt_change_does_not(ctx):
    from knowledge_engine.analysis_reuse import reuse_identical_analyses
    from knowledge_engine.analysis import analysis_chunks,document_analysis_spec
    s,store,state,scope,_=ctx
    doc=SourceDocument(source_id='one',url=scope.root,platform='notion',title='Policy',content_hash='same',
        access_status='FETCHED',metadata={'public':True,'completeness':{'status':'PARTIAL'}},
        segments=[Segment(location='one',text='Exact policy')])
    store.put(doc);chunk=next(analysis_chunks(doc,s,state));fp,version,_=document_analysis_spec(chunk,s,state)
    state['analyses'][chunk['chunk_id']]={'source_id':'one','chunk':chunk['chunk_id'],'fingerprint':fp,'prompt_version':version,
        'result':{'summary':'Exact policy','document_category':'policy','department_candidates':[],'role_candidates':[],
            'task_signals':[],'semantic_references':[],'missing_information':[]}}
    doc.metadata['completeness']['status']='VISIBLE_CONTENT_COMPLETE';store.put(doc)
    assert reuse_identical_analyses(s,store,state)['collection_metadata_updates']==1
    assert state['analysis_history'][chunk['chunk_id']][0]['fingerprint']==fp
    doc.metadata['completeness']['status']='COMPLETENESS_UNKNOWN';store.put(doc)
    s.values['OPENAI_REASONING_EFFORT']='different-test-effort'
    assert reuse_identical_analyses(s,store,state)['collection_metadata_updates']==0


def test_child_analysis_cannot_add_a_second_full_budget(ctx):
    from knowledge_engine.service import Engine
    s,store,state,_,_=ctx
    state['usage']={'calls':2,'input_tokens':100,'output_tokens':200,'estimated_cost_usd':1.25}
    store.save_run(state)
    child=copy.deepcopy(state);child.update(run_id='child',parent_run=store.run_id,usage={})
    Store(s,'child').save_run(child)
    before=s.integer('MAX_TOTAL_TOKENS_PER_RUN');cost=s.number('MAX_API_COST_USD_PER_RUN')
    engine=Engine(s,run_id='child',resume=True)
    try:
        assert engine.s.integer('MAX_TOTAL_TOKENS_PER_RUN')==before-300
        assert engine.s.number('MAX_API_COST_USD_PER_RUN')==cost-1.25
    finally:engine.close()


def test_candidate_gate_caches_decisions_and_rejects_invented_proof(ctx):
    from knowledge_engine.analysis import AnalysisPipeline
    from knowledge_engine.candidate_review import review_candidates
    from knowledge_engine.schemas import TaskCandidateReview
    s,store,state,scope,discovery=ctx;calls=[]
    store.put(SourceDocument(source_id='one',url=scope.root,platform='notion',access_status='FETCHED',
        metadata={'public':True},segments=[Segment(location='one',text='Observed actual activity')]))
    citation={'source_id':'one','location':'one','quote':'Observed actual activity'}
    groups=[{'name':name,'signal_ids':[name],'merge_reason':'Observed'} for name in ['actual','bad_quote','missing','example','planned']]
    signals={g['name']:{'task_hint':g['name'],'activity':{'value':'Observed activity','status':'FACT','evidence':[citation]},
        'trigger':{'value':'Observed trigger'},'outputs':[],'operational_status':'OBSERVED'} for g in groups}
    contexts={k:{'source_id':'one'} for k in signals}
    pipeline=AnalysisPipeline(s,store,state,None,discovery)
    def ask(purpose,data,schema,**kwargs):
        calls.append(data);decisions=[]
        for item in data['groups']:
            name=item['name'];proof={**citation,'quote':'Invented'} if name=='bad_quote' else citation
            decisions.append({'group_id':item['group_id'],'decision':'EXCLUDE' if name=='example' else ('NEEDS_EVIDENCE' if name=='missing' else 'DEFINE'),
                'reason':'Fixture decision, not live company validation','evidence':[proof]})
        return TaskCandidateReview(decisions=decisions)
    pipeline.ask=ask
    assert {g['name'] for g in review_candidates(pipeline,groups,signals,contexts)}=={'actual','planned'}
    assert len(calls)==1
    review_candidates(pipeline,groups,signals,contexts);assert len(calls)==1
    signals['actual']['activity']['value']='New observed information'
    review_candidates(pipeline,groups,signals,contexts)
    assert len(calls)==2 and len(calls[-1]['groups'])==1


def test_zero_call_drafts_keep_unknown_purpose_and_scope_and_exact_evidence(ctx):
    from knowledge_engine.task_drafts import build_task_drafts
    from knowledge_engine.analysis import validate_tasks
    from knowledge_engine.storage import digest
    _,store,state,scope,_=ctx
    doc=SourceDocument(source_id='one',url=scope.root,platform='notion',access_status='FETCHED',metadata={'public':True},
        segments=[Segment(location='one',text='Observed original activity')]);store.put(doc)
    citation={'source_id':'one','location':'one','quote':'Observed original activity'}
    fact={'value':'Observed activity','status':'FACT','evidence':[citation]}
    signal={'task_hint':'Observed workflow','department':'Suggested only','activity':fact,'trigger':fact,
        'inputs_and_policies':[fact],'procedure':[fact],'outputs':[fact]}
    state['analyses']={'chunk':{'source_id':'one','chunk':'chunk','result':{'task_signals':[signal]}}}
    state['task_groups']=[{'name':'Observed workflow','signal_ids':['chunk:0'],'merge_reason':'Observed'}]
    tid='task_'+digest('chunk:0')[:16]
    state['task_candidate_reviews']={tid:{'decision':'DEFINE','evidence':[citation]}}
    drafts=build_task_drafts([doc],state);task=drafts[0]['task']
    assert drafts[0]['new_paid_calls']==0 and drafts[0]['independent_review']=='PENDING'
    assert all(f in task for f in TASK_FIELDS) and task['department_name'] is None
    assert task['definition_and_purpose']['status']==task['target_and_scope']['status']=='UNKNOWN'
    assert task['main_activities'][0]['evidence']==[citation]
    assert all(not x['issues'] for x in validate_tasks([task],[doc])[0]['fields'].values())
    from knowledge_engine.analysis_reuse import restore_cited_tasks
    result=restore_cited_tasks(store,state,{'tasks':[task],'reviews':{tid:{'verdict':'SUPPORTED','field_findings':[],'conflicts':[],'missing_queries':[]}}},'saved-snapshot')
    assert result['restored_as_partial']==[tid] and state['reviews'][tid]['verdict']=='PARTIAL'
    assert state['task_source_version_review'][tid]['independent_semantic_revalidation']=='PENDING'


def test_unchanged_budget_checkpoint_prevents_another_paid_analysis(ctx):
    from knowledge_engine.service import Engine
    from knowledge_engine.providers import BudgetStop
    s,store,state,_,_=ctx
    state['budget_block']={'approved_limits':{k:s.number(k) for k in
        ('MAX_TOTAL_TOKENS_PER_RUN','MAX_API_COST_USD_PER_RUN','MAX_LLM_CALLS_PER_RUN')}}
    store.save_run(state);engine=Engine(s,run_id=store.run_id,resume=True)
    try:
        with pytest.raises(BudgetStop):engine.paid_budget_checkpoint()
        s.values['MAX_TOTAL_TOKENS_PER_RUN']=str(s.integer('MAX_TOTAL_TOKENS_PER_RUN')+1)
        engine.paid_budget_checkpoint()
    finally:engine.close()


def test_recovery_does_not_exclude_unreviewed_new_images(ctx):
    from knowledge_engine.recovery import recover_run
    s,store,state,scope,discovery=ctx
    for sid,metadata in [('new',{'public':True}),('reviewed',{'public':True,
        'analysis_exclusion_reason':'Four existing Root profile/avatar illustrations were inspected locally on 2026-11-27'})]:
        store.put(SourceDocument(source_id=sid,url='https://example.com/'+sid+'.png',platform='image',access_status='FETCHED',metadata=metadata))
    recover_run(SimpleNamespace(s=s,store=store,state=state,scope=scope,discovery=discovery))
    values={d.source_id:d for d in store.documents()}
    assert values['new'].analysis_status=='PENDING_REVIEW'
    assert values['reviewed'].analysis_status=='EXCLUDED_IRRELEVANT'


def test_inventory_review_batches_cache_progress_and_filter_unknown_sources(ctx):
    from knowledge_engine.inventory_review import review_inventory
    from knowledge_engine.analysis import AnalysisPipeline
    from knowledge_engine.schemas import InventoryReview
    s,store,state,scope,discovery=ctx;calls=[]
    store.put(SourceDocument(source_id='one',url=scope.root,platform='notion',access_status='FETCHED',metadata={'public':True}))
    inventory=[{'task_id':'t','department_name':None,'task_name':{'value':'Observed work'},'operational_status':'OBSERVED'}]
    signal={'task_hint':'Observed work','activity':{'value':'Observed activity '*40},'department':None,'operational_status':'OBSERVED'}
    sources=[{'source_id':'one','summary':'Chunk '+str(i),'task_signals':[signal]} for i in range(45)]
    pipeline=AnalysisPipeline(s,store,state,None,discovery)
    def ask(purpose,data,schema,**kwargs):
        calls.append(data)
        return InventoryReview(possible_duplicates=[],uncovered_source_ids=['one','invented'],classification_findings=[],missing_queries=[])
    pipeline.ask=ask
    result=review_inventory(pipeline,inventory,sources)
    assert len(calls)==3 and max(len(x['unlinked_work_sources']) for x in calls)<=20
    assert result['uncovered_source_ids']==['one'] and result['scope']['all_scheduled_batches_complete']
    review_inventory(pipeline,inventory,sources);assert len(calls)==3


def test_large_tool_observations_remain_valid_bounded_json():
    from knowledge_engine.discovery import bounded_tool_result
    value=[{'source_id':'source_'+str(i)*40,'text':'한글 "quoted" content '*100} for i in range(60)]
    result=bounded_tool_result(value,1000)
    assert len(result)<=1000
    parsed=json.loads(result)
    assert parsed['truncated'] is True and parsed['source_ids']
    assert value[0]['text'].startswith('한글')  # The original observation is untouched.
    assert json.loads(bounded_tool_result({'count':2},1000))=={'count':2}


def test_task_validation_rejects_unobserved_urls_and_dangling_task_relations(ctx):
    from knowledge_engine.analysis import validate_tasks
    _,_,_,scope,_=ctx
    fact={'value':'https://unknown.example/fiction','status':'FACT',
        'evidence':[{'source_id':'s','location':'one','quote':'policy'}]}
    task={k:copy.deepcopy(fact) for k in TASK_FIELDS};task.update(task_id='t',related_task_ids=['missing'])
    doc=SourceDocument(source_id='s',url=scope.root,platform='notion',segments=[Segment(location='one',text='policy')])
    checks=validate_tasks([task],[doc])[0]
    assert all('unobserved_url' in f['issues'] for f in checks['fields'].values())
    assert 'invalid_related_task_id' in checks['metadata_issues']


def test_snapshot_recovery_unions_virtual_rows_without_network(ctx):
    from knowledge_engine.recovery import recover_run
    s,store,state,scope,d=ctx
    rid='b'*32
    shots=[{'step':0,'blocks':[{'id':'a'*32,'type':'notion-collection_view_page-block','text':'db'},
        {'id':rid,'type':'notion-page-block','text':'record A'}]},
        {'step':1,'blocks':[{'id':'c'*32,'type':'notion-page-block','text':'record B'}]}]
    doc=SourceDocument(source_id=source_key(scope.root),url=scope.root,platform='notion',access_status='FETCHED',
        raw_content=json.dumps(shots),metadata={'public':True},segments=[Segment(location='block:a',text='db')])
    store.put(doc)
    report=recover_run(SimpleNamespace(s=s,store=store,state=state,discovery=d))
    result=store.documents()[0]
    assert report['observed_unique_record_ids']==2 and len(state['queue'])==2
    assert result.raw_content==doc.raw_content
    assert result.metadata['completeness']['status']=='COMPLETENESS_UNKNOWN'
    assert all(r['body_status']=='METADATA_ONLY' for r in result.metadata['database_records'])


def test_interrupted_public_dom_is_salvaged_without_new_request(ctx):
    from knowledge_engine.recovery import recover_run
    s,store,state,scope,discovery=ctx
    source=SourceDocument(source_id=source_key(scope.root),url=scope.root,platform='unknown',access_status='RATE_LIMITED')
    store.put(source)
    folder=s.path('DATA_DIR','./data')/'browser'/store.run_id/source.source_id/'attempts'/'interrupted';folder.mkdir(parents=True)
    snapshots=[{'step':0,'blocks':[{'id':'b'*32,'text':'Observed original company paragraph. '*4,'type':'notion-text-block'}],
        'links':[{'url':'https://fixture.notion.site/'+'c'*32}]}]
    (folder/'snapshots.json').write_text(json.dumps(snapshots),encoding='utf-8')
    report=recover_run(SimpleNamespace(s=s,store=store,state=state,scope=scope,discovery=discovery))
    restored=store.documents()[0]
    assert report['interrupted_sources_salvaged']==1 and restored.access_status=='FETCHED'
    assert restored.processing_status=='PARTIAL' and restored.metadata['interrupted_fetch']['status']=='RATE_LIMITED'
    assert restored.metadata['completeness']['reasons']==['RECOVERED_INTERRUPTED_DOM']
    assert len(state['queue'])==1 and restored.segments[0].text==snapshots[0]['blocks'][0]['text']


def test_edge_ignores_filter_buttons_and_non_scrollable_overflow(ctx,monkeypatch):
    from pathlib import Path
    from playwright.sync_api import sync_playwright
    from knowledge_engine.browser import NotionBrowserConnector
    if not Path('C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe').exists():pytest.skip('Installed Edge required')
    s,_,_,scope,_=ctx;database='aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa'
    html=f'''<html><title>Offline overflow fixture</title><body><div class="notion-frame">
    <div data-block-id="{database}" class="notion-collection_view_page-block">
    <button aria-expanded="false" aria-label="필터" onclick="window.filterClicks=(window.filterClicks||0)+1">Filter</button>
    <div class="notion-table-view" style="width:200px;overflow:visible"><div style="width:800px">Unscrollable overflow</div></div>
    </div><div data-block-id="bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb" class="notion-text-block">{'Observed original text. '*10}</div>
    </div></body></html>'''
    with sync_playwright() as p:
        browser=p.chromium.launch(channel='msedge',headless=True);page=browser.new_page()
        connector=NotionBrowserConnector(s,scope);connector.page=page;connector.allowed_hosts={'fixture.notion.site':'8.8.8.8'}
        monkeypatch.setattr(connector,'_start',lambda url:None)
        monkeypatch.setattr(page,'goto',lambda *a,**kw:page.set_content(html))
        try:
            doc=connector.fetch(scope.root)
            assert doc.metadata['completeness']['stop_reason']=='STABLE_SCROLL_BOUNDARY'
            assert not any('toggle_expansion_failed' in s for s in doc.metadata['completeness']['reasons'])
            assert page.evaluate('window.filterClicks||0')==0
        finally:browser.close()


def test_official_api_pages_relations_and_nested_blocks(ctx):
    from knowledge_engine.connectors import NotionAPIConnector
    s,_,_,scope,_=ctx;c=NotionAPIConnector(s,None);calls=[]
    def api(path,method='GET',body=None,params=None):
        calls.append((path,params))
        if path=='pages/'+'a'*32:return {'properties':{'Title':{'type':'title','title':[{'plain_text':'A'}]},
            'Previous':{'type':'relation','id':'rel','has_more':True,'relation':[]}}}
        if '/properties/' in path:
            if not params.get('start_cursor'):return {'results':[{'relation':{'id':'b'*32}}],'has_more':True,'next_cursor':'r2'}
            return {'results':[{'relation':{'id':'c'*32}}],'has_more':False}
        if path=='blocks/'+'a'*32+'/children':
            if not params.get('start_cursor'):return {'results':[{'id':'nested','type':'toggle','has_children':True,'toggle':{}}],'has_more':True,'next_cursor':'b2'}
            return {'results':[{'id':'last','type':'paragraph','paragraph':{'rich_text':[{'plain_text':'last'}]}}],'has_more':False}
        if path=='blocks/nested/children':return {'results':[{'id':'inner','type':'paragraph','paragraph':{'rich_text':[{'plain_text':'inside'}]}}],'has_more':False}
        pytest.fail(path)
    c.api=api;doc=c.fetch(scope.root)
    assert len(doc.relations)==2 and len(doc.segments)==4
    assert doc.metadata['completeness']['scope']=='authorized_page_blocks_and_paginated_relations'
    assert not doc.metadata['public']
    assert any(x[1] and x[1].get('start_cursor')=='r2' for x in calls)


def test_official_api_database_listing_does_not_claim_record_bodies(ctx):
    from knowledge_engine.connectors import NotionAPIConnector
    s,_,_,scope,_=ctx;c=NotionAPIConnector(s,None)
    def api(path,method='GET',body=None,params=None):
        if path.startswith('pages/'):raise FetchError('ACCESS_DENIED','not a page')
        if path.startswith('databases/'):return {'title':[{'plain_text':'DB'}],'data_sources':[{'id':'ds'}]}
        if path=='data_sources/ds':return {'properties':{}}
        if path=='views':return {'results':[{'id':'view'}],'has_more':False}
        if path=='views/view':return {'id':'view','filter':{'property':'status'},'sorts':[]}
        if path=='data_sources/ds/query':
            return {'results':[{'id':'b'*32 if not body.get('start_cursor') else 'c'*32}],
                'has_more':not bool(body.get('start_cursor')),'next_cursor':'next'}
        pytest.fail(path)
    c.api=api;doc=c.fetch(scope.root)
    assert len(doc.outgoing_links)==2
    assert not doc.metadata['completeness']['record_bodies_verified']
    assert doc.metadata['views'][0]['filter']=={'property':'status'}


def test_unchanged_model_tool_calls_stop(ctx):
    _,store,state,scope,d=ctx
    class Provider:
        calls=0
        def call_tools(self,*args,**kwargs):
            self.calls+=1
            call=SimpleNamespace(type='function_call',name='get_graph_neighbors',arguments=json.dumps({'source_id':source_key(scope.root)}),call_id=str(self.calls))
            call.model_dump=lambda **kwargs:{'type':'function_call','name':call.name,'arguments':call.arguments,'call_id':call.call_id}
            return SimpleNamespace(output=[call])
    d.provider=Provider();doc=SourceDocument(source_id=source_key(scope.root),url=scope.root,platform='notion')
    d.tool_loop(doc,[],{})
    assert d.provider.calls==2
    assert store.events('semantic_stop')[-1]['value']['reason']=='unchanged_tool_results'


def test_field_repair_preserves_other_fields_rejects_false_quotes():
    from knowledge_engine.analysis import apply_patch
    fact={'value':'old','status':'FACT','evidence':[{'source_id':'s','location':'block:1','quote':'original'}]}
    task={k:copy.deepcopy(fact) for k in TASK_FIELDS};task['task_id']='fixture-task'
    doc=SourceDocument(source_id='s',url='https://example.com',platform='web',segments=[Segment(location='block:1',text='original revised')])
    patch=TaskPatch.model_validate({'changes':[{'field':'procedure','facts':[{'value':'new procedure','status':'FACT','evidence':[{'source_id':'s','location':'block:1','quote':'revised'}]}]}],'reason':'new evidence'})
    before=copy.deepcopy(task)
    assert apply_patch(task,patch,[doc])==['procedure']
    assert all(task[f]==before[f] for f in TASK_FIELDS if f!='procedure')
    patch.changes[0].facts[0].evidence[0].quote='fabricated'
    assert apply_patch(task,patch,[doc])==[]


def test_expected_browser_abort_does_not_open_circuit(ctx):
    from knowledge_engine.browser import NotionBrowserConnector
    from knowledge_engine.requests_control import RequestController
    s,store,_,scope,_=ctx;c=RequestController(s,store);browser=NotionBrowserConnector(s,scope,store,controller=c)
    url=scope.root
    for _ in range(4):
        c.admit('notion_public');browser.network_urls[url]+=1
        browser._observe_failure(SimpleNamespace(url=url,failure='net::ERR_ABORTED'))
    assert c.state('notion_public')['circuit']=='CLOSED'
    assert c.state('notion_public')['active_requests']==0
    assert c.state('notion_public')['cancelled_requests']==4


def test_semantic_tools_cannot_leak_raw_recruiting_values(ctx):
    from knowledge_engine.sheet_stats import annotate_sheet
    _,store,_,scope,d=ctx
    doc=SourceDocument(source_id='s',url='https://docs.google.com/spreadsheets/d/id/edit',platform='google_sheets',
        access_status='FETCHED',metadata={'public':True},title='지원자 기록',normalized_content='PRIVATE_NAME',
        raw_content=json.dumps({'values':{'지원자 기록':[['성명','전형 상태'],['PRIVATE_NAME','면접']]}}),
        segments=[Segment(location='지원자 기록!A2:B2',text='PRIVATE_NAME')])
    annotate_sheet(doc);store.put(doc)
    assert 'PRIVATE_NAME' not in str(d.execute_tool('get_document_text',{'source_id':'s'},doc))
    assert not d.execute_tool('search_discovered_sources',{'query':'PRIVATE_NAME'},doc)


def test_numeric_budget_is_not_redacted_and_event_json_survives_quotes(ctx):
    s,store,_,_,_=ctx
    value={'budget':2000000,'cost':0.5024620000000001,'text':'quoted "value"'}
    store.event('fixture',value)
    assert store.events('fixture')[0]['value']==value


def test_legacy_numeric_redaction_recovery_keeps_original_row(ctx):
    _,store,_,_,_=ctx
    raw='{"cost":0.50246[REDACTED]0001}'
    store.db.execute('INSERT INTO events VALUES (?,?,?,?)',(store.run_id,'fixture','api_attempt',raw));store.db.commit()
    value=store.events('api_attempt')[0]['value']
    assert value['cost']==0.5024620000000001
    assert value['_legacy_numeric_redaction_recovery']['configuration']=='MAX_TOTAL_TOKENS_PER_RUN'
    assert store.db.execute('SELECT value FROM events').fetchone()[0]==raw


def test_overflow_split_preserves_original_locations_and_text(ctx):
    from knowledge_engine.analysis import analysis_chunks
    from knowledge_engine.retrieval import chunks
    s,_,state,_,_=ctx
    doc=SourceDocument(source_id='s',url='https://example.com',platform='web',content_hash='h',segments=[Segment(location='block:original',text='A'*5000)])
    original=list(chunks(doc,s))[0];state['analysis_splits']=[original['chunk_id']]
    smaller=list(analysis_chunks(doc,s,state))
    assert len(smaller)==4
    assert ''.join(p['text'] for c in smaller for p in c['parts'])=='A'*5000
    assert all(c['parent_chunk']==original['chunk_id'] and c['location']=='block:original' for c in smaller)


def test_workbook_titles_and_multiple_headers_do_not_corrupt_totals():
    from knowledge_engine.sheet_stats import annotate_sheet
    rows=[['예산'],['관리 부서','재무·회계부','관리 담당자','담당'],
          ['반기','실제 수입','실제 지출'],['2026-H1',100,50],[],
          ['예산 ID','반기','편성액','부서'],['BUD-01','2026-H1',25,'재무'],['합계',None,25,None]]
    doc=SourceDocument(source_id='s',platform='google_sheets',url='https://example.com',raw_content=json.dumps({'values':{'예산':rows}}))
    annotate_sheet(doc);tables=doc.metadata['structured_summaries'][0]['tables']
    assert [t['header_row'] for t in tables]==[3,6]
    assert tables[0]['numeric_columns']['실제 수입']['sum']=='100'
    assert tables[1]['numeric_columns']['편성액']['sum']=='25'
    assert tables[1]['total_rows_excluded_from_sums']==[8]


def test_exact_session_identifier_links_repositories_and_calendar():
    from knowledge_engine.graph import build_graph
    docs=[SourceDocument(source_id=sid,url='https://example.com/'+sid,title=sid,platform=platform,
        segments=[Segment(location='event:one' if platform=='google_calendar' else 'block:one',text='EDU-2026-H1-01')])
        for sid,platform in [('n','notion'),('r','github'),('c','google_calendar')]]
    graph=build_graph(docs,{'root_url':'https://example.com','edges':[],'tasks':[]})
    assert any(e['type']=='HAS_REPOSITORY' and e['target']=='r' for e in graph['edges'])
    assert any(e['type']=='SCHEDULED_AT' for e in graph['edges'])
    assert not graph['validation']['citation_issues']


def test_atomic_checkpoint_retries_windows_sharing_violation(tmp_path,monkeypatch):
    from pathlib import Path
    from knowledge_engine.storage import atomic_json
    import knowledge_engine.storage as storage
    destination=tmp_path/'checkpoint.json';destination.write_text('{"old":true}')
    actual=Path.replace;calls=[]
    def replace(path,target):
        calls.append(path)
        if len(calls)<=2:
            assert json.loads(destination.read_text())=={'old':True}
            raise PermissionError('Windows sharing violation')
        return actual(path,target)
    monkeypatch.setattr(Path,'replace',replace);monkeypatch.setattr(storage.time,'sleep',lambda value:None)
    atomic_json(destination,{'new':True})
    assert len(calls)==3 and json.loads(destination.read_text())=={'new':True}
    assert not list(tmp_path.glob('*.tmp'))


def test_recovery_reuses_fetched_source_and_keeps_view_provenance(ctx):
    from knowledge_engine.recovery import recover_run
    s,store,state,scope,discovery=ctx
    url='https://fixture.notion.site/'+'b'*32+'?v=one'
    doc=SourceDocument(source_id=source_key(url),url=url,platform='web',access_status='FETCHED',raw_content='saved')
    store.put(doc);discovery.enqueue(url,scope.root)
    recover_run(SimpleNamespace(s=s,store=store,state=state,scope=scope,discovery=discovery))
    assert not state['queue'] and doc.source_id in state['visited']
    assert scope.grants[doc.source_id]['view_ids']==['one']


def test_exact_reference_title_beats_incidental_identifier_mentions():
    from knowledge_engine.references import resolve_references
    target=SourceDocument(source_id='target',url='https://example.com/target',title='회계 지침',platform='notion',
        access_status='FETCHED',metadata={'public':True},normalized_content='POL-2026-H1-01',segments=[Segment(location='block:1',text='원문')])
    index=SourceDocument(source_id='index',url='https://example.com/index',title='전체 자료 목록',platform='notion',
        access_status='FETCHED',metadata={'public':True},normalized_content='POL-2026-H1-01',segments=[Segment(location='block:2',text='목록')])
    state={'references':[{'candidate_title':'회계 지침','identifiers':['POL-2026-H1-01']}]}
    resolve_references(state,[target,index])
    assert state['references'][0]['evidence_status']=='RESOLVED'
    assert state['references'][0]['resolution_candidates'][0]['source_id']=='target'


def test_specialized_tools_keep_private_ungranted_and_applicant_rows_local(ctx):
    from knowledge_engine.semantic_tools import execute
    from knowledge_engine.sheet_stats import annotate_sheet
    _,store,_,scope,controller=ctx
    url='https://docs.google.com/spreadsheets/d/fixture/edit';scope.grant_link(scope.root,url)
    doc=SourceDocument(source_id=source_key(url),url=url,title='지원자 기록',platform='google_sheets',access_status='FETCHED',
        metadata={'public':True},raw_content=json.dumps({'values':{'지원자 기록':[['성명','전형 상태'],['PRIVATE_NAME','면접']]}}),
        segments=[Segment(location='지원자 기록!A2:B2',text='PRIVATE_NAME')])
    annotate_sheet(doc);store.put(doc)
    hidden=SourceDocument(source_id='hidden',url='https://docs.google.com/document/d/hidden/edit',title='hidden',
        platform='google_docs',access_status='FETCHED',metadata={'public':False},segments=[Segment(location='p:1',text='PRIVATE_DATA')])
    store.put(hidden)
    assert 'PRIVATE_NAME' not in str(execute(controller,'get_document_evidence',{'source_id':doc.source_id}))
    assert not execute(controller,'search_by_keyword',{'query':'PRIVATE_NAME'})
    assert not execute(controller,'search_by_keyword',{'query':'PRIVATE_DATA'})
    assert execute(controller,'get_document',{'source_id':'hidden'}).get('error')
    assert execute(controller,'query_spreadsheet',{'source_id':doc.source_id,'tab':'지원자 기록'})['summaries'][0]['tables'][0]['workflow_counts']['전형 상태']=={'면접':1}


def test_mcp_tool_pagination_enforces_immutable_read_only_allowlist(ctx):
    import asyncio
    from knowledge_engine.mcp_connector import NotionMCPConnector
    s,store,_,scope,_=ctx;s.values['MCP_READ_ONLY_TOOLS']=['notion-fetch','notion-search','notion-create-pages']
    connector=NotionMCPConnector(s,scope,store);calls=[]
    class Session:
        async def list_tools(self,cursor=None):
            calls.append(cursor)
            if cursor is None:return SimpleNamespace(tools=[SimpleNamespace(name='notion-fetch',annotations=None)],nextCursor='second')
            return SimpleNamespace(tools=[SimpleNamespace(name='notion-search',annotations=SimpleNamespace(readOnlyHint=False)),SimpleNamespace(name='notion-create-pages',annotations=None)],nextCursor=None)
    tools=asyncio.run(connector._tools(Session()))
    assert [tool.name for tool in tools]==['notion-fetch'] and calls==[None,'second']


@pytest.mark.skipif(__import__('os').name!='nt',reason='Windows DPAPI storage')
def test_windows_dpapi_oauth_tokens_are_encrypted_at_rest(tmp_path):
    import asyncio
    from knowledge_engine.mcp_connector import WindowsTokenStorage
    from mcp.shared.auth import OAuthToken
    path=tmp_path/'synthetic.dpapi';storage=WindowsTokenStorage(path)
    token=OAuthToken(access_token='synthetic-test-token-only',token_type='Bearer')
    asyncio.run(storage.set_tokens(token))
    assert b'synthetic-test-token-only' not in path.read_bytes()
    assert asyncio.run(storage.get_tokens()).access_token==token.access_token


def test_retrieval_traverses_exact_session_link_to_calendar(ctx):
    from knowledge_engine.retrieval import HybridSearch
    s,store,_,_,_=ctx
    for sid,platform,text in [('repo','github','EDU-2026-H1-01 검색 예제'),('calendar','google_calendar','EDU-2026-H1-01 정기 일정')]:
        store.put(SourceDocument(source_id=sid,url='https://example.com/'+sid,title=sid,platform=platform,access_status='FETCHED',
            metadata={'public':True},segments=[Segment(location='block:1',text=text)]))
    search=HybridSearch(s,store,{'edges':[],'tasks':[]},None)
    result=search.search('검색',embedding=False,k=1)
    assert any(c['source_id']=='calendar' and c.get('retrieval')=='graph' for c in result)
