import json
from types import SimpleNamespace
import pytest
from config import Settings
from knowledge_engine.security import canonical, source_key, ScopePolicy, PolicyError, FetchError, public_addresses, SafeHTTP
from knowledge_engine.schemas import SourceDocument, Segment, TASK_FIELDS, TaskDefinition
from knowledge_engine.storage import Store
from knowledge_engine.providers import UsageTracker, BudgetStop, OpenAIProvider, ProcessingDenied
from knowledge_engine.discovery import DiscoveryController
from knowledge_engine.retrieval import chunks
from knowledge_engine.analysis import validate_tasks


@pytest.fixture
def settings(tmp_path):
    env=tmp_path/'.env'
    env.write_text('OPENAI_API_KEY=test-key-value-never-print\nALLOW_EXTERNAL_LLM_PROCESSING=false\n',encoding='utf-8')
    pricing=tmp_path/'prices.json'
    pricing.write_text(json.dumps({'models':{'test':{'input':1,'output':2,'source_url':'https://example.com','verified_at':'2026-11-27'}}}))
    return Settings(env,{'SQLITE_PATH':str(tmp_path/'db.sqlite'),'DATA_DIR':str(tmp_path/'data'),
        'OUTPUT_DIR':str(tmp_path/'outputs'),'MODEL_PRICING_PATH':str(pricing),'LLM_DEFAULT_MODEL':'test',
        'MAX_LLM_CALLS_PER_RUN':'2','MAX_TOTAL_TOKENS_PER_RUN':'10000','MAX_API_COST_USD_PER_RUN':'0.01',
        'OPENAI_API_KEY':'test-key-value-never-print','ALLOW_EXTERNAL_LLM_PROCESSING':'false'})


@pytest.mark.parametrize('url',['file:///etc/passwd','https://user:password@example.com/x','http://example.com:22','javascript:alert(1)','https://example.com/?token=secret'])
def test_unsafe_url_rejected(url):
    with pytest.raises((PolicyError,ValueError)):canonical(url)


def test_notion_views_preserved_identity_deduplicated():
    a='https://company.notion.site/Title-123456781234123412341234567890ab?v=view&pvs=25#x'
    b='https://www.notion.so/12345678-1234-1234-1234-1234567890ab'
    assert '?v=view' in canonical(a)
    assert source_key(a)==source_key(b)


def test_private_and_mixed_dns_rejected(monkeypatch):
    monkeypatch.setattr('socket.getaddrinfo',lambda *a,**kw:[(2,1,6,'',('8.8.8.8',443)),(2,1,6,'',('127.0.0.1',443))])
    with pytest.raises(PolicyError):public_addresses('example.com',443)


def test_scope_requires_authorized_parent_and_real_link():
    scope=ScopePolicy('https://company.notion.site/123456781234123412341234567890ab')
    with pytest.raises(PolicyError):scope.grant_link('https://unrelated.example/x','https://docs.google.com/document/d/test/edit')
    with pytest.raises(PolicyError):scope.grant_link(scope.root,'https://unrelated.example/x')
    allowed=scope.grant_link(scope.root,'https://docs.google.com/document/d/test/edit')
    assert scope.allows(allowed)


def test_paid_budget_reservation_persists_and_blocks(settings):
    store=Store(settings,'test-run');state={}
    tracker=UsageTracker(settings,store,state)
    tracker.reserve('test',100,50)
    tracker.reserve('test',100,50)
    assert store.load_run()['usage']['calls']==2
    with pytest.raises(BudgetStop):tracker.reserve('test',1,1)


def test_unknown_price_blocks_before_call(settings):
    tracker=UsageTracker(settings,Store(settings,'test'),{})
    with pytest.raises(BudgetStop):tracker.reserve('unpriced-model',1,1)
    assert tracker.usage['calls']==0


def test_no_external_consent_blocks_before_network(settings,monkeypatch):
    p=OpenAIProvider(settings,Store(settings,'test'),{})
    with pytest.raises(ProcessingDenied):p.generate([{'role':'user','content':'company source'}])
    assert p.tracker.usage['calls']==0


def test_sensitive_text_and_key_masked(settings):
    p=OpenAIProvider(settings,Store(settings,'test'),{})
    value=p.sanitize({'text':'test-key-value-never-print person@example.com 010-1234-5678'})
    assert value['text']=='[REDACTED] [EMAIL] [PERSONAL_ID]'


def test_mutating_http_method_prohibited(settings):
    with pytest.raises(PolicyError):SafeHTTP(settings).request('DELETE','https://example.com/resource')


def test_bfs_cycle_and_resume_keeps_all_children(settings):
    root='https://example.com/root';a='https://example.com/a';b='https://example.com/b'
    store=Store(settings,'run');state={'queue':[],'visited':[],'edges':[],'limitations':[]}
    scope=ScopePolicy(root)
    class Router:
        def fetch(self,url):
            return SourceDocument(source_id=source_key(url),url=url,platform='web',title=url,
                access_status='FETCHED',processing_status='NORMALIZED',outgoing_links={root:[a,b],a:[root,b],b:[]}[url])
    controller=DiscoveryController(settings,store,state,scope,Router())
    controller.enqueue(root)
    controller.drain()
    assert len(state['visited'])==3
    assert not state['queue']
    assert len(store.load_run()['visited'])==3
    assert len(state['edges'])==4


def test_agent_cannot_enqueue_fabricated_url(settings):
    root='https://example.com/root';store=Store(settings,'run')
    scope=ScopePolicy(root);state={'queue':[],'visited':[],'edges':[]}
    doc=SourceDocument(source_id=source_key(root),platform='web',url=root)
    store.put(doc)
    controller=DiscoveryController(settings,store,state,scope,None)
    with pytest.raises(PolicyError):controller.execute_tool('enqueue_discovery_candidate',{'url':'https://example.com/invented'},doc)


def test_all_chunk_content_preserves_original_locations(settings):
    doc=SourceDocument(source_id='a',platform='test',url='https://example.com',content_hash='h',
        segments=[Segment(location='cell:A1',text='a'*1500),Segment(location='cell:B2',text='b'*50)])
    cs=list(chunks(doc,settings))
    parts=[p for c in cs for p in c['parts']]
    assert ''.join(p['text'] for p in parts if p['location']=='cell:A1')=='a'*1500
    assert ''.join(p['text'] for p in parts if p['location']=='cell:B2')=='b'*50


def test_exact_quote_is_not_automatically_semantic_validation():
    fact={'value':'claim','status':'FACT','evidence':[{'source_id':'a','location':'block:1','quote':'evidence'}]}
    task={'task_id':'t',**{f:fact for f in TASK_FIELDS}}
    doc=SourceDocument(source_id='a',url='https://example.com',platform='test',segments=[Segment(location='block:1',text='evidence exists')])
    result=validate_tasks([task],[doc])
    assert result[0]['fields']['task_name']['status']=='PENDING_SEMANTIC_REVIEW'
    task['task_name']={**fact,'evidence':[{'source_id':'a','location':'block:1','quote':'invented'}]}
    result=validate_tasks([task],[doc])
    assert 'quote_not_present' in result[0]['fields']['task_name']['issues']


def test_eight_required_fields_are_enforced():
    for field in TASK_FIELDS:assert field in TaskDefinition.model_fields
    with pytest.raises(Exception):TaskDefinition.model_validate({'task_id':'invalid'})


def test_browser_200_shell_with_rate_limited_script_is_not_success(settings,monkeypatch):
    from knowledge_engine.browser import NotionBrowserConnector, PlaywrightTimeout
    url='https://company.notion.site/123456781234123412341234567890ab'
    scope=ScopePolicy(url);browser=NotionBrowserConnector(settings,scope)
    class Locator:
        def evaluate_all(self,*args):return []
    class Page:
        def locator(self,*args):return Locator()
        def goto(self,*args,**kwargs):return SimpleNamespace(status=200,headers={})
        def wait_for_selector(self,*args,**kwargs):
            browser.response_failures.append({'status':429,'url':'https://company.notion.site/_assets/app.js'})
            raise PlaywrightTimeout('timeout')
    browser.page=Page();browser.allowed_hosts={'company.notion.site':'8.8.8.8'}
    monkeypatch.setattr(browser,'_start',lambda url:None)
    with pytest.raises(FetchError) as caught:browser.fetch(url)
    assert caught.value.status=='RATE_LIMITED'


def test_refresh_failure_preserves_collected_source(settings):
    url='https://example.com/root';scope=ScopePolicy(url);store=Store(settings,'run')
    doc=SourceDocument(source_id=source_key(url),url=url,platform='web',access_status='FETCHED',raw_content='original',normalized_content='original')
    store.put(doc)
    class Router:
        def fetch(self,url):raise FetchError('RATE_LIMITED','HTTP 429')
    state={'queue':[],'visited':[],'edges':[],'limitations':[]}
    discovery=DiscoveryController(settings,store,state,scope,Router())
    discovery.enqueue(url);discovery.drain()
    assert store.documents()[0].raw_content=='original'
    assert state['queue'] and not state['visited']


def test_browser_asset_cache_never_caches_429_or_source_data(settings):
    from knowledge_engine.browser import NotionBrowserConnector
    url='https://company.notion.site/123456781234123412341234567890ab'
    browser=NotionBrowserConnector(settings,ScopePolicy(url))
    browser.allowed_hosts={'company.notion.site':'8.8.8.8'}
    def response(path,status=200,control='public, max-age=3600'):
        return SimpleNamespace(status=status,url='https://company.notion.site'+path,
            headers={'cache-control':control,'content-type':'application/javascript'},body=lambda:b'public versioned asset')
    browser._cache_asset(response('/_assets/version.js',429))
    browser._cache_asset(response('/api/v3/getPublicPageData'))
    browser._cache_asset(response('/_assets/private.js',control='private, max-age=3600'))
    assert not browser.asset_cache
    browser._cache_asset(response('/_assets/version.js'))
    assert len(browser.asset_cache)==1
