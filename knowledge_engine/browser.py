"""Public Notion DOM collection using installed Edge, without login or private API replay."""
import json
import re
import uuid
import time
from collections import Counter
from urllib.parse import urlsplit, urljoin
from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeout
from .schemas import SourceDocument, Segment
from .security import canonical, public_addresses, notion_id, PolicyError, FetchError, source_key
from .storage import digest, now, atomic_json
from .requests_control import RequestController, RequestDeferred, service_for


SNAPSHOT_JS = r'''() => {
 const container=document.querySelector('.notion-peek-renderer')||document;
 const root=container.querySelector('.notion-page-content') || container.querySelector('.notion-frame') || container.querySelector('main') || document.body;
 const blocks=[...root.querySelectorAll('[data-block-id]')].map(e=>({
   id:e.getAttribute('data-block-id'), text:e.innerText,
   parent_id:e.parentElement?.closest('[data-block-id]')?.getAttribute('data-block-id')||null,
   type:[...e.classList].find(x=>x.startsWith('notion-')&&x.endsWith('-block'))||'block',
   record:e.classList.contains('notion-collection-item'),
   cells:[...e.querySelectorAll('.notion-table-view-cell')].map(c=>c.innerText)
 }));
 const links=[...root.querySelectorAll('a[href],iframe[src],embed[src]')].map(e=>({
   url:e.href||e.src,text:e.innerText||e.title||'',type:e.tagName
 }));
 const controls=[...root.querySelectorAll('[aria-expanded="false"],.notion-toggle-block > div > div[role="button"]')]
   .filter(e=>e.getBoundingClientRect().width>0)
   .map(e=>({label:e.getAttribute('aria-label'),text:e.innerText}));
 return {blocks,links,text:root.innerText,controls,title:container.querySelector('h1')?.innerText||document.title};
}'''


class NotionBrowserConnector:
    def __init__(self,s,scope,store=None,headed=None,controller=None):
        self.s,self.scope,self.store=s,scope,store
        self.headless=s.flag('BROWSER_HEADLESS',True) if headed is None else not headed
        self.playwright=None
        self.browser=None
        self.context=None
        self.page=None
        self.allowed_hosts={}
        self.blocked_requests=[]
        self.page_errors=[]
        self.response_failures=[]
        self.asset_cache={}
        self.asset_cache_bytes=0
        self.controller=controller or (RequestController(s,store) if store else None)
        self.metrics={'browser_creations':0,'context_creations':0,'page_creations':0,'navigations':0,
                      'network_requests':0,'cache_hits':0,'blocked_requests':0}
        self.deferred=None
        self.network_urls=Counter()
        self.cache_served_urls=set()
        self.closing=False
        self.attempt_folder=None

    def _start(self,url):
        if self.page:
            return
        root_host=urlsplit(self.scope.root).hostname
        hosts={root_host,'www.notion.so','app.notion.com','www.notion.com','notion.so','notion.com',
               'fonts.gstatic.com','fonts.googleapis.com'}
        hosts.update(urlsplit(v['url']).hostname for v in self.scope.grants.values() if notion_id(v['url']))
        for host in hosts:
            try:
                self.allowed_hosts[host]=public_addresses(host,443)[0]
            except OSError:
                continue
        rules=', '.join(f'MAP {h} {ip}' for h,ip in self.allowed_hosts.items())+', MAP * ~NOTFOUND, EXCLUDE localhost'
        self.playwright=sync_playwright().start()
        self.browser=self.playwright.chromium.launch(channel='msedge',headless=self.headless,
            args=['--host-resolver-rules='+rules,'--disable-quic'])
        self.context=self.browser.new_context(locale='ko-KR',service_workers='block',accept_downloads=False)
        self.metrics['browser_creations']+=1;self.metrics['context_creations']+=1
        self.context.route('**/*',self._route)
        self.page=self.context.new_page()
        self.metrics['page_creations']+=1
        self.page.on('pageerror',lambda e:self.page_errors.append(str(e)))
        self.page.on('response',self._observe_response)
        self.page.on('requestfailed',self._observe_failure)
        self.page.on('response',self._cache_asset)
        self.page.set_default_timeout(5000)

    def _route(self,route):
        request=route.request
        u=urlsplit(request.url)
        if u.scheme in ('data','blob'):
            route.continue_(); return
        host=u.hostname
        allowed=host in self.allowed_hosts and u.scheme=='https' and not u.username
        # Browser may issue POST only to observed read APIs. No transactions or arbitrary tools.
        if request.method not in ('GET','HEAD','OPTIONS'):
            read_methods={'getAppConfig','ping','getPublicPageData','loadCachedPageChunkV2','loadPageChunk',
                          'syncRecordValuesSpaceInitial','syncRecordValuesMain','getPublicSpaceData',
                          'getUserAnalyticsSettings','getBacklinksForBlockInitial','getExternalIntegrations',
                          'getFeatureBillingData','queryCollection','getRecordValues','getCollectionData',
                          'queryCollectionView','getCollectionViewResults','search'}
            allowed=allowed and u.path.startswith('/api/v3/') and u.path.rsplit('/',1)[-1] in read_methods
        if request.is_navigation_request() and request.frame==self.page.main_frame and notion_id(request.url):
            allowed=allowed and self.scope.allows(request.url)
        # No embedded external navigation. Its source URL is discovered from the parent DOM instead.
        if request.is_navigation_request() and request.frame!=self.page.main_frame:
            allowed=False
        if allowed:
            cached=self.asset_cache.get(request.url)
            if not cached and self.store and '/_assets/' in u.path:
                import base64
                entry=self.store.cache_get('browser_asset:'+digest(request.url))
                if entry and entry['expires_epoch']>time.time():
                    cached={'headers':entry['headers'],'body':base64.b64decode(entry['body']),
                            'expires_at':time.monotonic()+entry['expires_epoch']-time.time()}
            if request.method=='GET' and cached and cached['expires_at']>time.monotonic():
                self.metrics['cache_hits']+=1
                self.cache_served_urls.add(request.url)
                if self.controller:self.controller.cache_hit(service_for(request.url))
                route.fulfill(status=200,headers=cached['headers'],body=cached['body'])
            else:
                try:
                    if self.controller:self.controller.admit(service_for(request.url),subresource=True)
                except RequestDeferred as exc:
                    self.deferred=exc;route.abort('blockedbyclient');return
                self.metrics['network_requests']+=1
                self.network_urls[request.url]+=1
                route.continue_()
        else:
            self.metrics['blocked_requests']+=1
            self.blocked_requests.append({'host':host,'path':u.path,'method':request.method})
            route.abort('blockedbyclient')

    def _cache_asset(self,response):
        # Playwright route interception disables native HTTP caching. Reuse only public,
        # versioned static assets with cacheable response headers; never cache source APIs.
        if response.status!=200 or '/_assets/' not in urlsplit(response.url).path or response.url in self.asset_cache or response.url in self.cache_served_urls:
            return
        if urlsplit(response.url).hostname not in self.allowed_hosts:return
        control=response.headers.get('cache-control','').lower()
        age=re.search(r'max-age=(\d+)',control)
        if 'no-store' in control or 'private' in control or not age or int(age[1])<=0:return
        if self.asset_cache_bytes>50000000:return
        try:
            body=response.body()
            if len(body)>8000000:return
            headers={k:v for k,v in response.headers.items() if k.lower() not in ('content-encoding','content-length','set-cookie')}
            self.asset_cache[response.url]={'headers':headers,'body':body,'expires_at':time.monotonic()+min(int(age[1]),86400)}
            self.asset_cache_bytes+=len(body)
            if self.store:
                import base64
                self.store.cache_set('browser_asset:'+digest(response.url),{'headers':headers,
                    'body':base64.b64encode(body).decode(),'expires_epoch':time.time()+min(int(age[1]),86400)})
        except Exception:
            return

    def _observe_response(self,response):
        # Fulfilled assets are local cache hits, not HTTP requests.
        if response.from_service_worker:return
        if response.status>=400:self.response_failures.append({'status':response.status,'url':response.url,'headers':{
            k:v for k,v in response.headers.items() if k.lower() in ('retry-after','cf-mitigated','x-ratelimit-reset')}})
        if self.controller and self.network_urls[response.request.url]>0:
            self.network_urls[response.request.url]-=1
            classification=self.controller.record(service_for(response.url),response.status,response.headers)
            if classification=='RATE_LIMITED':
                state=self.controller.state(service_for(response.url))
                self.deferred=RequestDeferred(state['service'],state.get('next_request_at'),'RATE_LIMITED')

    def _observe_failure(self,request):
        if self.network_urls[request.url]>0:
            self.network_urls[request.url]-=1
            if self.controller:
                if self.closing or 'ERR_ABORTED' in str(request.failure):self.controller.cancel(service_for(request.url))
                else:
                    self.controller.record(service_for(request.url),None,network_error=True)
                    if self.store:self.store.event('browser_network_failure',{'host':urlsplit(request.url).hostname,
                        'path':urlsplit(request.url).path,'failure':str(request.failure)})

    def close(self):
        self.closing=True
        if self.context:
            self.context.close()
        if self.browser:
            self.browser.close()
        if self.playwright:
            self.playwright.stop()
        if self.controller:
            for url,count in self.network_urls.items():
                for _ in range(count):self.controller.cancel(service_for(url))
        self.network_urls.clear();self.closing=False
        self.context=self.browser=self.playwright=self.page=None

    def fetch(self,url):
        if self.controller:self.controller.admit('notion_public',navigation=True)
        self.metrics['navigations']+=1
        self.deferred=None
        try:return self._fetch(url)
        finally:
            if self.controller:self.controller.finish_navigation('notion_public')
            if self.store:self.store.event('browser_metrics',dict(self.metrics))

    def _fetch(self,url):
        if not self.scope.allows(url):
            raise PolicyError('Browser navigation is outside observed scope')
        self.attempt_folder=None
        if self.store:
            self.attempt_folder=self.s.path('DATA_DIR','./data')/'browser'/self.store.run_id/source_key(url)/'attempts'/uuid.uuid4().hex
            self.attempt_folder.mkdir(parents=True,exist_ok=True)
        if self.page and urlsplit(url).hostname not in self.allowed_hosts:
            self.close()
        self._start(url)
        page=self.page
        self.response_failures=[]
        self.page_errors=[]
        target_id=notion_id(url)
        existing=page.locator('a[href]').evaluate_all('(es,id)=>es.filter(e=>e.href.replaceAll("-", "").includes(id)&&e.getClientRects().length&&getComputedStyle(e).visibility!=="hidden"&&(!document.querySelector(".notion-peek-renderer")||e.closest(".notion-peek-renderer"))).map(e=>e.getAttribute("href"))',target_id)
        if existing:
            link=page.locator('a[href="'+existing[0].replace('"','\\"')+'"]')
            link.first.click(timeout=5000)
            page.wait_for_url(lambda current:notion_id(str(current))==target_id,timeout=self.s.integer('BROWSER_TIMEOUT_SECONDS',60)*1000)
            page.wait_for_timeout(1200)
            response=None
        else:
            response=page.goto(url,wait_until='domcontentloaded',timeout=self.s.integer('BROWSER_TIMEOUT_SECONDS',60)*1000)
        if response and response.status in (401,403,429):
            status='RATE_LIMITED' if response.status==429 else 'ACCESS_DENIED'
            delay=response.headers.get('retry-after','60')
            raise FetchError(status,f'HTTP {response.status}; Retry-After={delay}; no challenge bypass attempted',retry_after=int(delay) if delay.isdigit() else 60)
        current_url=getattr(page,'url','')
        if current_url.startswith(('http://','https://')) and notion_id(current_url)!=target_id:
            raise FetchError('TRANSIENT_FAILURE','Browser did not reach the requested observed page ID; preserve frontier')
        selector='.notion-page-content, .notion-collection_view_page-block, .notion-collection-view, .notion-table-view'
        if __import__('urllib.parse',fromlist=['parse_qs']).parse_qs(urlsplit(current_url).query).get('p'):
            selector='.notion-peek-renderer .notion-page-content'
        try:
            # Inspect essential subresources too: a 200 HTML shell with 429 scripts is not success.
            loaded=False
            for _ in range(max(1,self.s.integer('BROWSER_TIMEOUT_SECONDS',60)//2)):
                if self.deferred:raise self.deferred
                limited=[r for r in self.response_failures if r['status']==429 and urlsplit(r['url']).hostname==urlsplit(url).hostname]
                if limited:
                    self._save_failure(url,'RATE_LIMITED')
                    raise FetchError('RATE_LIMITED','HTTP 429 on essential Notion subresources; preserve frontier and wait for cooldown')
                try:
                    page.wait_for_selector(selector,timeout=2000);loaded=True;break
                except PlaywrightTimeout:pass
            if not loaded:raise PlaywrightTimeout('Notion DOM did not render within configured timeout')
        except PlaywrightTimeout:
            body=page.locator('body').inner_text()
            if self.store:
                folder=self.s.path('DATA_DIR','./data')/'browser'/self.store.run_id/source_key(url)
                folder.mkdir(parents=True,exist_ok=True)
                (folder/'failed_dom.html').write_text(page.content(),encoding='utf-8')
                atomic_json(folder/'failure.json',{'body':body,'blocked':self.blocked_requests,'url':page.url,
                    'page_errors':self.page_errors,'response_failures':self.response_failures})
            if not page.locator('[data-block-id]').count() or len(body)<100:
                raise FetchError('ACCESS_DENIED',f'No rendered Notion content; HTTP {response.status if response else "unknown"}; {body[:150]}')
        page.wait_for_timeout(1500)
        seen={}; link_map={}; snapshots=[]; state_count=[]; expanded=set(); pagination=0; unresolved=[]; records={};stop_reason='SCROLL_LIMIT'
        for step in range(160):
            if self.deferred:
                self._save_failure(url,self.deferred.status)
                raise self.deferred
            if any(r['status']==429 for r in self.response_failures):
                self._save_failure(url,'RATE_LIMITED')
                raise FetchError('RATE_LIMITED','HTTP 429 while loading Notion rows; existing source checkpoint retained')
            shot=page.evaluate(SNAPSHOT_JS)
            # Snapshot before every action: Notion virtualizes offscreen blocks and database rows.
            if shot['text'] and (not snapshots or shot['text']!=snapshots[-1]['text']):
                snapshots.append({'step':step,'observed_at':now(),'view_id':__import__('urllib.parse',fromlist=['parse_qs']).parse_qs(urlsplit(page.url).query).get('v',[None])[0],**shot})
                if self.attempt_folder:atomic_json(self.attempt_folder/'snapshots.json',snapshots)
            for b in shot['blocks']:
                if b['text'].strip():
                    key=b['id']
                    old=seen.get(key)
                    if old is None or len(b['text'])>=len(old['text']):
                        seen[key]=b
                    if b.get('record'):
                        record_url=f'https://{urlsplit(url).hostname}/'+b['id'].replace('-','')
                        records[key]={'id':key,'url':record_url,'cells':b.get('cells',[]),'text':b['text']}
                        link_map[record_url]={'url':record_url,'text':b['text'].split('\n')[0],
                                             'type':'DATABASE_RECORD','evidence_location':'block:'+key}
            for link in shot['links']:
                u=urljoin(page.url,link['url'])
                if u.startswith(('http://','https://')):
                    link_map[u]=link
            # Only explicit expansion controls, never arbitrary document buttons.
            toggles=page.locator(', '.join(selector+' [role="button"][aria-expanded="false"]' for selector in
                ('.notion-toggle-block','.notion-header-block','.notion-sub_header-block','.notion-sub_sub_header-block')))
            did_expand=False
            for i in range(min(toggles.count(),30)):
                toggle=toggles.nth(i)
                if not toggle.is_visible():
                    continue
                key=toggle.evaluate('(e)=>(e.closest("[data-block-id]")?.dataset.blockId||"")+":"+(e.getAttribute("aria-label")||"")')
                if key in expanded:
                    continue
                expanded.add(key)
                try:
                    toggle.click(timeout=1500); page.wait_for_timeout(500); did_expand=True
                except Exception:
                    unresolved.append('toggle_expansion_failed:'+key)
                break
            if did_expand:
                continue
            # The default public table's load-more is a read-only UI action.
            more=page.get_by_role('button',name=re.compile(r'^(Load more|더 보기|더 불러오기|더 많이 불러오기|추가 로드)$',re.I))
            did_more=False
            for i in range(more.count()):
                if more.nth(i).is_visible():
                    more.nth(i).click(); page.wait_for_timeout(1000); pagination+=1; did_more=True; break
            if did_more:
                continue
            horizontal=page.evaluate('''() => {
                const es=[...document.querySelectorAll('.notion-table-view, .notion-scroller, .notion-collection-view')]
                  .filter(e=>e.scrollWidth>e.clientWidth+30&&e.clientWidth>100);
                let moved=false;
                for(const e of es){if(e.scrollLeft+e.clientWidth<e.scrollWidth-5){const before=e.scrollLeft;e.scrollLeft+=e.clientWidth*.75;if(Math.abs(e.scrollLeft-before)>.5)moved=true;}}
                return moved;
            }''')
            if horizontal:
                page.wait_for_timeout(400)
                continue
            position=page.evaluate('''() => {
                let es=[document.scrollingElement,...document.querySelectorAll('div')].filter(e=>e&&e.scrollHeight>e.clientHeight+30&&e.clientHeight>100);
                const main=es.filter(e=>e.className&&String(e.className).includes('notion-scroller'));
                if(main.length) es=main;
                const positions=es.map(e=>{const before=e.scrollTop;e.scrollTop+=Math.max(300,e.clientHeight*.7);return [before,e.scrollTop,e.scrollHeight,e.clientHeight]});
                if(positions.some(p=>p[1]>p[0])) for(const e of document.querySelectorAll('.notion-table-view, .notion-scroller, .notion-collection-view')) e.scrollLeft=0;
                return positions;
            }''')
            state=(len(seen),len(link_map),json.dumps(position))
            state_count.append(state)
            if len(state_count)>=4 and len(set(state_count[-4:]))==1:
                stop_reason='STABLE_SCROLL_BOUNDARY'
                break
            page.wait_for_timeout(650)
        else:
            unresolved.append('browser_scroll_limit')
        body='\n\n'.join(f'[{b["id"]}] {b["text"]}' for b in seen.values())
        if not body or len(body)<80:
            raise FetchError('ACCESS_DENIED','No meaningful public Notion content found in DOM')
        loading=page.locator('.notion-loading-spinner:visible, [aria-busy="true"]:visible').count()
        visible_complete=stop_reason=='STABLE_SCROLL_BOUNDARY' and not unresolved and loading==0
        is_database=bool(page.locator('.notion-collection_view_page-block[data-block-id="'+str(uuid.UUID(notion_id(url)))+'"]').count())
        doc=SourceDocument(source_id=source_key(url),platform='notion',title=shot.get('title') or page.title(),url=canonical(url),
            document_type='database' if is_database else 'page',
            raw_content=json.dumps(snapshots,ensure_ascii=False),normalized_content=body,
            segments=[Segment(location='block:'+b['id'],text=b['text']) for b in seen.values()],
            outgoing_links=list(link_map),fetched_at=now(),access_status='FETCHED',processing_status='VISIBLE_CONTENT_COMPLETE' if visible_complete and not is_database else 'PARTIAL',
            metadata={'connector':'edge_public_dom','public':True,'http_status':response.status if response else None,
                'final_url':page.url,'headless':self.headless,'block_count':len(seen),'snapshot_count':len(snapshots),
                'expanded_toggle_count':len(expanded),'load_more_clicks':pagination,'links':list(link_map.values()),
                'last_scroll_states':state_count[-4:],
                'database_records':list(records.values()),'record_count':len(records),
                'completeness':{'status':'VISIBLE_CONTENT_COMPLETE' if visible_complete else 'PARTIAL',
                    'scope':'observed_public_view','stop_reason':stop_reason,'loading_indicators':loading,
                    'body_present':True,'database_total_verified':False,'reasons':unresolved+['PUBLIC_PERMISSION_SCOPE_UNVERIFIED']},
                'limitations':['Public DOM cannot prove completeness of hidden views, permissions or relations']+unresolved,
                'blocked_request_count':len(self.blocked_requests)},content_hash=digest(body))
        if self.store:
            folder=self.attempt_folder
            (folder/'final_dom.html').write_text(page.content(),encoding='utf-8')
            atomic_json(folder/'snapshots.json',snapshots)
            page.screenshot(path=str(folder/'final.png'),full_page=False)
            doc.metadata['browser_artifacts']=str(folder)
        return doc

    def _save_failure(self,url,status):
        if self.store:
            folder=self.attempt_folder or self.s.path('DATA_DIR','./data')/'browser'/self.store.run_id/source_key(url)/'attempts'/uuid.uuid4().hex
            folder.mkdir(parents=True,exist_ok=True)
            (folder/'failed_dom.html').write_text(self.page.content(),encoding='utf-8')
            atomic_json(folder/'failure.json',{'body':self.page.locator('body').inner_text(),'status':status,
                'blocked':self.blocked_requests,'url':self.page.url,'page_errors':self.page_errors,
                'response_failures':self.response_failures})
