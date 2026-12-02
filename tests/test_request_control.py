"""New regressions; all original tests remain unchanged."""
from datetime import datetime,timezone
from email.utils import format_datetime
import json
from types import SimpleNamespace
import pytest
from config import Settings
from knowledge_engine.storage import Store
from knowledge_engine.requests_control import RequestController,RequestDeferred,service_for


@pytest.fixture
def context(tmp_path):
    price=tmp_path/'price.json';price.write_text(json.dumps({'models':{'test':{'input':1,'output':2,'source_url':'https://example.com','verified_at':'2026-11-27'}}}))
    env=tmp_path/'.env';env.write_text('OPENAI_API_KEY=fixture-test-secret\nOPENAI_MODEL=test\nOPENAI_REASONING_EFFORT=medium\n')
    # Keep real or empty process credentials from overriding this offline fixture.
    s=Settings(env,{'OPENAI_API_KEY':'fixture-test-secret','LLM_API_KEY':'',
        'SQLITE_PATH':str(tmp_path/'db.sqlite'),'DATA_DIR':str(tmp_path/'data'),
        'OUTPUT_DIR':str(tmp_path/'outputs'),'MODEL_PRICING_PATH':str(price),'ALLOW_EXTERNAL_LLM_PROCESSING':'false',
        'MAX_LLM_CALLS_PER_RUN':'100','MAX_TOTAL_TOKENS_PER_RUN':'1000000','MAX_API_COST_USD_PER_RUN':'10'})
    store=Store(s,'test');clock=[1800000000.0]
    controller=RequestController(s,store,clock=lambda:clock[0],sleep=lambda delay:clock.__setitem__(0,clock[0]+delay))
    return s,store,controller,clock


def test_long_retry_after_is_never_capped(context):
    _,_,c,clock=context;c.admit('notion_public');c.record('notion_public',429,{'Retry-After':'3600'})
    assert c.state('notion_public')['next_request_at']==clock[0]+3600
    with pytest.raises(RequestDeferred):c.admit('notion_public')


def test_api_credit_exhaustion_requires_explicit_single_recheck(context):
    from knowledge_engine.providers import error_classification_message
    import httpx
    _,_,controller,clock=context
    response=httpx.Response(429,json={'error':{'code':'credit_balance_exhausted','type':'insufficient_quota','message':'do not log this text'}})
    message=error_classification_message(response)
    assert 'credit_balance_exhausted' in message and 'do not log' not in message
    controller.admit('openai');controller.record('openai',429,message=message)
    clock[0]+=86400
    with pytest.raises(RequestDeferred) as blocked:controller.admit('openai')
    assert blocked.value.status=='WAITING_FOR_BILLING'
    assert controller.state('openai')['next_request_at'] is None
    controller.retry_quota_once('openai');controller.admit('openai')
    assert controller.state('openai')['circuit']=='HALF_OPEN'
    with pytest.raises(RequestDeferred):controller.admit('openai')
    controller.record('openai',429,message=message)
    with pytest.raises(RequestDeferred):controller.admit('openai')
    with pytest.raises(ValueError):controller.retry_quota_once('notion_public')


def test_saved_billing_block_uses_cache_without_reserving_or_sending(context,monkeypatch):
    from pydantic import BaseModel
    from knowledge_engine.providers import OpenAIProvider
    s,store,controller,_=context
    class Answer(BaseModel):
        value:str
    state={};provider=OpenAIProvider(s,store,state)
    monkeypatch.setattr(provider.client.responses,'create',lambda **kw:pytest.fail('Billing-blocked request reached the network'))
    controller.record('openai',429,message='insufficient_quota')
    messages=[{'role':'user','content':'uncached'}]
    with pytest.raises(RequestDeferred):provider.structured_generate(messages,Answer,company_data=False)
    with pytest.raises(RequestDeferred):list(provider.structured_many([messages],Answer,company_data=False))
    assert state['usage']['calls']==0 and store.events('api_attempt')==[]
    key=provider._structured_key(messages,Answer,'default','structured')
    store.cache_set(key,{'value':'saved'})
    assert provider.structured_generate(messages,Answer,company_data=False).value=='saved'
    assert state['usage']['calls']==0
    provider.client.close()


def test_cache_write_pricing_reconciles_legacy_usage_and_blocks_underpriced_reservation(context):
    from knowledge_engine.costs import usage_cost
    from knowledge_engine.providers import UsageTracker,BudgetStop
    s,store,_,_=context
    path=s.path('MODEL_PRICING_PATH','')
    prices=json.loads(path.read_text());price=prices['models']['test']
    price.update(input=1,output=5,cache_write_30m=1.25,cache_write_12h=2.5)
    path.write_text(json.dumps(prices))
    unknown={'model':'test','input_tokens':1000,'output_tokens':100,'estimated_cost_usd':.0015}
    assert usage_cost(unknown,price)[0]==pytest.approx(.00175)
    known={**unknown,'input_tokens_details':{'cached_tokens':200,'cache_write_tokens':700,
        'cache_write_tokens_details':{'ttl_30m_tokens':600,'ttl_12h_tokens':100}}}
    assert usage_cost(known,price)[0]==pytest.approx(.0018)
    store.event('api_attempt',{'attempt_id':'old','purpose':'test','model':'test',
        'reserved_input_tokens':1000,'reserved_output_tokens':100,'reserved_cost_usd':.0015})
    store.event('api_usage',{**unknown,'attempt_id':'old','purpose':'test'})
    tracker=UsageTracker(s,store,{})
    assert tracker.usage['estimated_cost_usd']==pytest.approx(.00175)
    assert store.events('api_usage')[0]['value']['estimated_cost_usd']==.0015
    fresh=UsageTracker(s,Store(s,'fresh'),{})
    s.values['MAX_API_COST_USD_PER_RUN']='0.0016'
    with pytest.raises(BudgetStop,match='cost'):fresh.reserve('test',1000,100)
    assert fresh.usage['calls']==0


def test_http_date_retry_after(context):
    _,_,c,clock=context
    date=format_datetime(datetime.fromtimestamp(clock[0]+900,tz=timezone.utc),usegmt=True)
    c.record('github',429,{'Retry-After':date})
    assert c.state('github')['next_request_at']==clock[0]+900


def test_later_asset_without_retry_after_cannot_shorten_deadline(context):
    _,_,c,clock=context;c.record('notion_public',429,{'Retry-After':'3600'})
    c.record('notion_public',429,{})
    assert c.state('notion_public')['next_request_at']>=clock[0]+3600


def test_github_exhausted_success_response_stops_next_request(context):
    _,_,c,clock=context;c.admit('github');c.record('github',200,{'X-RateLimit-Remaining':'0','X-RateLimit-Reset':str(int(clock[0]+300))})
    with pytest.raises(RequestDeferred):c.admit('github')
    assert c.state('github')['restriction']=='PRIMARY_RATE_LIMIT'


def test_backoff_and_half_open_single_probe(context):
    _,_,c,clock=context;c.record('notion_public',429)
    first=c.state('notion_public')['next_request_at'];assert first>=clock[0]+60
    clock[0]=first+1;c.admit('notion_public')
    assert c.state('notion_public')['circuit']=='HALF_OPEN'
    with pytest.raises(RequestDeferred):c.admit('notion_public')
    c.record('notion_public',429)
    assert c.state('notion_public')['next_request_at']>=clock[0]+120


def test_successful_probe_closes_circuit(context):
    _,_,c,clock=context;c.record('notion_public',429,{'Retry-After':'60'});clock[0]+=61
    c.admit('notion_public');c.record('notion_public',200)
    assert c.state('notion_public')['circuit']=='CLOSED'


def test_inflight_success_does_not_clear_rate_limit(context):
    _,_,c,_=context;c.record('notion_public',429,{'Retry-After':'300'});c.record('notion_public',200)
    assert c.state('notion_public')['circuit']=='OPEN'


def test_concurrent_asset_429s_are_one_rate_limit_episode(context):
    _,_,c,_=context
    for _ in range(5):c.record('notion_public',429)
    assert c.state('notion_public')['rate_limit_count']==1
    assert c.state('notion_public')['next_request_at'] is not None


def test_controller_state_is_shared_and_restored(context):
    s,_,c,clock=context;c.record('notion_public',429,{'Retry-After':'600'})
    other=RequestController(s,Store(s,'other'),clock=lambda:clock[0])
    with pytest.raises(RequestDeferred):other.admit('notion_public')
    other.admit('google_sheets');other.record('google_sheets',200)
    assert other.state('google_sheets')['network_requests']==1


def test_github_403_rate_limit_and_access_denied_differ(context):
    _,_,c,clock=context
    assert c.record('github',403,{'X-RateLimit-Remaining':'0','X-RateLimit-Reset':str(int(clock[0]+600))})=='RATE_LIMITED'
    assert c.state('github')['next_request_at']>=clock[0]+600
    assert c.record('web:restricted',403,{},'permission denied')=='ACCESS_DENIED'
    assert c.state('web:restricted')['circuit']=='CLOSED'


def test_explicit_notion_policy_block_requires_manual_review(context):
    _,_,c,_=context;c.record('notion_public',403,{},'error code: 1010')
    assert c.state('notion_public')['next_request_at'] is None
    with pytest.raises(RequestDeferred):c.admit('notion_public')


def test_page_navigation_concurrency_and_interval(context):
    _,_,c,clock=context;c.admit('notion_public',navigation=True)
    with pytest.raises(RequestDeferred):c.admit('notion_public',navigation=True)
    c.finish_navigation('notion_public');before=clock[0];c.admit('notion_public',navigation=True)
    assert clock[0]>=before+8


def test_all_notion_public_hosts_share_bucket_but_official_api_is_separate():
    assert service_for('https://a.notion.site/a')==service_for('https://b.notion.site/b')=='notion_public'
    assert service_for('https://api.notion.com/v1/pages/a')=='notion_api'


def test_analysis_cache_includes_reasoning_and_survives_new_run(context):
    from knowledge_engine.providers import OpenAIProvider
    from knowledge_engine.schemas import StrictModel
    class Probe(StrictModel):answer:str
    s,store,_,_=context;state={};p=OpenAIProvider(s,store,state);calls=[]
    def create(**kwargs):
        calls.append(kwargs)
        return SimpleNamespace(status='completed',output_text='{"answer":"ok"}',usage=SimpleNamespace(input_tokens=5,output_tokens=3))
    p.client.responses.create=create
    messages=[{'role':'user','content':'synthetic'}]
    p.structured_generate(messages,Probe,company_data=False)
    p.structured_generate(messages,Probe,company_data=False)
    assert len(calls)==1 and p.client.max_retries==0
    assert calls[0]['reasoning']['effort']=='medium'
    assert calls[0]['service_tier']=='default'
    from knowledge_engine.providers import ProcessingDenied
    with pytest.raises(ProcessingDenied,match='30m'):
        p._payload(messages,company_data=False,prompt_cache_options={'ttl':'12h'})
    with pytest.raises(ProcessingDenied,match='standard'):
        p._payload(messages,company_data=False,service_tier='priority')
    second=OpenAIProvider(s,Store(s,'another-run'),{})
    second.client.responses.create=lambda **kwargs:pytest.fail('Successful cross-run cache should be reused')
    second.structured_generate(messages,Probe,company_data=False)
    s.values['OPENAI_REASONING_EFFORT']='high'
    p.structured_generate(messages,Probe,company_data=False)
    assert len(calls)==2


def test_two_workers_do_not_lose_shared_request_counts(context):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    s,_,controller,_=context;barrier=Barrier(2)
    def worker():
        c=RequestController(s,Store(s,'worker'));barrier.wait()
        for _ in range(20):c.admit('github');c.record('github',200)
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures=[pool.submit(worker) for _ in range(2)]
        for future in futures:future.result()
    assert controller.state('github')['network_requests']==40
    assert controller.state('github')['active_requests']==0


def test_parallel_llm_reservations_reconcile_out_of_order_and_reuse_cache(context):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from knowledge_engine.providers import OpenAIProvider,UsageTracker
    from knowledge_engine.schemas import StrictModel
    class Answer(StrictModel):answer:str
    s,store,_,_=context;state={};p=OpenAIProvider(s,store,state);barrier=Barrier(3)
    payloads=[]
    def worker(payload):
        payloads.append(payload);barrier.wait(timeout=5)
        return SimpleNamespace(status='completed',output_text='{"answer":"ok"}',usage=SimpleNamespace(input_tokens=5,output_tokens=3))
    p._worker_response=worker
    messages=[[{'role':'user','content':str(i)}] for i in range(3)]
    outputs=list(p.structured_many(messages,Answer,company_data=False))
    assert len(outputs)==3 and all(error is None and value.answer=='ok' for _,value,error in outputs)
    assert len(payloads)==3 and all(v['reasoning']['effort']=='medium' for v in payloads)
    attempts=store.events('api_attempt');assert len({e['value']['attempt_id'] for e in attempts})==3
    fresh=UsageTracker(s,store,{}).usage
    assert fresh['calls']==3 and fresh['actual_input_tokens']==15 and fresh['unknown_or_failed_reserved_calls']==0
    p._worker_response=lambda payload:pytest.fail('Completed batch must use the shared cache')
    assert len(list(p.structured_many(messages,Answer,company_data=False)))==3


def test_parallel_llm_cannot_oversubscribe_call_budget(context):
    from knowledge_engine.providers import OpenAIProvider,BudgetStop
    from knowledge_engine.schemas import StrictModel
    class Answer(StrictModel):answer:str
    s,store,_,_=context;s.values['MAX_LLM_CALLS_PER_RUN']='1';p=OpenAIProvider(s,store,{})
    calls=[]
    def worker(payload):
        calls.append(payload);return SimpleNamespace(status='completed',output_text='{"answer":"ok"}',usage=SimpleNamespace(input_tokens=5,output_tokens=3))
    p._worker_response=worker
    with pytest.raises(BudgetStop):list(p.structured_many([[{'role':'user','content':str(i)}] for i in range(3)],Answer,company_data=False))
    assert len(calls)==1 and len(store.events('api_attempt'))==1


def test_keyword_retrieval_needs_no_query_embedding(context):
    from knowledge_engine.schemas import SourceDocument,Segment
    from knowledge_engine.retrieval import HybridSearch
    s,store,_,_=context
    store.put(SourceDocument(source_id='source',url='https://example.com',platform='web',access_status='FETCHED',
        title='교육 운영',metadata={'public':True},content_hash='h',segments=[Segment(location='block:1',text='교육 운영 절차와 회고')]))
    class Provider:
        count=0
        def embed(self,texts):self.count+=1;return [[1.0,0.0] for _ in texts]
    provider=Provider();search=HybridSearch(s,store,{'edges':[]},provider);search.index();assert provider.count==1
    assert search.search('교육 운영',embedding=False)
    assert search.search('교육 운영',embedding=False)
    assert provider.count==1


def test_original_raw_versions_are_retained(context):
    from knowledge_engine.schemas import SourceDocument
    s,store,_,_=context
    doc=SourceDocument(source_id='source',url='https://example.com',platform='web',raw_content='original',content_hash='old')
    store.put(doc);doc.raw_content='updated';doc.content_hash='new';store.put(doc)
    old=store.db.execute('SELECT value FROM source_versions WHERE id=?',('source',)).fetchone()[0]
    assert json.loads(old)['raw_content']=='original'


def test_public_calendar_recurrence_is_bounded():
    from knowledge_engine.calendar_data import parse_ical
    data=b'BEGIN:VCALENDAR\r\nVERSION:2.0\r\nBEGIN:VEVENT\r\nUID:test\r\nDTSTART:20260101T090000Z\r\nDURATION:PT1H\r\nRRULE:FREQ=DAILY\r\nSUMMARY:EDU-2026-H1-01\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n'
    result=parse_ical(data,'2026-01-01T00:00:00+00:00','2026-01-04T00:00:00+00:00')
    assert len(result['events'])==3
    assert result['events'][0]['identifiers']==['EDU-2026-H1-01']


def test_applicant_values_are_not_in_analysis_chunks():
    from knowledge_engine.sheet_stats import annotate_sheet
    from knowledge_engine.schemas import SourceDocument,Segment
    from knowledge_engine.retrieval import chunks
    doc=SourceDocument(source_id='s',url='https://example.com',platform='google_sheets',raw_content=json.dumps({'values':{'지원자 기록':[['성명','전형 상태'],['PRIVATE_NAME','면접']]}}),segments=[Segment(location='지원자 기록!A2:B2',text='PRIVATE_NAME')])
    annotate_sheet(doc)
    values=list(chunks(doc,Settings()))
    assert values and all('PRIVATE_NAME' not in c['text'] for c in values)


def test_mcp_mutation_tools_never_in_default_allowlist():
    s=Settings();allowed=s.get('MCP_READ_ONLY_TOOLS')
    assert 'notion-fetch' in allowed and not any('create' in x or 'update' in x or 'delete' in x for x in allowed)
