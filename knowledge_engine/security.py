"""Scope based on observed provenance, and DNS-pinned read-only HTTP."""
import ipaddress
import re
import socket
import time
import base64
import json as json_module
from urllib.parse import urlsplit, urlunsplit, parse_qs, urlencode, urljoin, unquote
import requests
from requests.adapters import HTTPAdapter
from urllib3 import PoolManager
from urllib3.connection import HTTPConnection, HTTPSConnection
from urllib3.connectionpool import HTTPConnectionPool, HTTPSConnectionPool
from urllib3.util.connection import create_connection


class PolicyError(RuntimeError):
    pass


class FetchError(RuntimeError):
    def __init__(self, status, detail, retry_after=60):
        self.status = status
        self.retry_after = retry_after
        super().__init__(detail)


def canonical(url):
    p = urlsplit(url.strip())
    if p.scheme not in ('https', 'http') or not p.hostname or p.username or p.password or p.port not in (None,80,443):
        raise PolicyError('Only HTTP(S) public resources without credentials are allowed')
    if any(k.lower() in ('key','token','access_token','auth') for k in parse_qs(p.query)):
        raise PolicyError('Credential-bearing source URL rejected')
    host = p.hostname.lower().rstrip('.')
    path = p.path.rstrip('/') or '/'
    query = {k:v for k,v in parse_qs(p.query).items() if k in ('id','src','v')}
    if host in ('docs.google.com','drive.google.com'):
        query = {k:v for k,v in query.items() if k=='id'}
    elif host.endswith('.notion.site') or host in ('notion.so','www.notion.so','app.notion.com'):
        modal=parse_qs(p.query).get('p',[])
        if modal and re.fullmatch(r'[a-f0-9]{32}|[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}',modal[0]):query['p']=modal
    return urlunsplit((p.scheme.lower(), host, path, urlencode(query,doseq=True), ''))


def notion_id(url):
    p = urlsplit(url)
    if not (p.hostname and (p.hostname.endswith('.notion.site') or p.hostname in ('notion.so','www.notion.so','app.notion.com'))):
        return None
    modal=parse_qs(p.query).get('p',[None])[0]
    if modal and re.fullmatch(r'[a-f0-9]{32}|[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}',modal):return modal.replace('-','')
    matches = re.findall(r'(?<![a-f0-9])([a-f0-9]{32}|[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12})(?![a-f0-9])',p.path)
    return matches[-1].replace('-','') if matches else None


def source_key(url):
    from .storage import digest
    u=canonical(url)
    n=notion_id(u)
    m=re.search(r'docs\.google\.com/(spreadsheets|document)/d/([^/]+)',u)
    return ('notion_'+n) if n else ('google_'+m[1]+'_'+m[2] if m else digest(u)[:32])


def public_addresses(host,port):
    addresses = list(dict.fromkeys(a[4][0] for a in socket.getaddrinfo(host,port,type=socket.SOCK_STREAM)))
    if not addresses or any(not ipaddress.ip_address(a).is_global for a in addresses):
        raise PolicyError('Private, local, reserved or mixed DNS addresses rejected')
    return addresses


class PinnedConnectionMixin:
    def _new_conn(self):
        addresses=public_addresses(self.host,self.port)
        last=None
        for address in addresses:
            try:
                return create_connection((address,self.port), self.timeout, source_address=self.source_address,
                                         socket_options=self.socket_options)
            except OSError as exc:
                last=exc
        raise last


class PinnedHTTP(PinnedConnectionMixin, HTTPConnection):
    pass


class PinnedHTTPS(PinnedConnectionMixin, HTTPSConnection):
    pass


class PinnedHTTPPool(HTTPConnectionPool):
    ConnectionCls=PinnedHTTP


class PinnedHTTPSPool(HTTPSConnectionPool):
    ConnectionCls=PinnedHTTPS


class PinnedAdapter(HTTPAdapter):
    def init_poolmanager(self,connections,maxsize,block=False,**kwargs):
        self.poolmanager=PoolManager(num_pools=connections,maxsize=maxsize,block=block,**kwargs)
        self.poolmanager.pool_classes_by_scheme={'http':PinnedHTTPPool,'https':PinnedHTTPSPool}


class SafeHTTP:
    def __init__(self, settings, controller=None):
        self.s=settings
        from .requests_control import RequestController
        from .storage import Store
        self.controller=controller or RequestController(settings,Store(settings))
        self.session=requests.Session()
        self.session.trust_env=False
        self.session.mount('https://',PinnedAdapter())
        self.session.mount('http://',PinnedAdapter())
        self.session.headers['User-Agent']='OrgIntelligenceMVP/0.1 (read-only)'

    def request(self, method, url, *, headers=None, params=None, json=None, read_api=False, redirect_suffixes=(), cache=True):
        if method != 'GET' and not (read_api and method=='POST'):
            raise PolicyError('Source mutation prohibited')
        canonical(url)
        from .requests_control import service_for,RequestDeferred
        from .storage import digest
        service=service_for(url)
        key='http:v2:'+digest(json_module.dumps([method,url,params,headers or {},json],sort_keys=True,ensure_ascii=False))
        cached=self.controller.store.cache_get(key) if cache and method=='GET' else None
        if cached and cached.get('expires_at',0)>time.time():
            response=requests.Response();response.status_code=cached['status'];response.url=cached['url']
            response.headers.update(cached['headers']);response._content=base64.b64decode(cached['body'])
            self.controller.cache_hit(service);return response
        allowed_host=urlsplit(url).hostname
        for attempt in range(self.s.integer('MAX_RETRIES',3)+1):
            try:
                current=url
                for _ in range(8):
                    public_addresses(urlsplit(current).hostname,urlsplit(current).port or (443 if current.startswith('https:') else 80))
                    self.controller.admit(service)
                    r=self.session.request(method,current,headers=headers,params=params,json=json,
                        timeout=self.s.integer('REQUEST_TIMEOUT_SECONDS',30),allow_redirects=False,stream=True)
                    if r.is_redirect:
                        self.controller.record(service,r.status_code,r.headers)
                        target=urljoin(current,r.headers['Location'])
                        canonical(target)
                        # Auth headers never cross origins; cross-domain export redirects require explicit support.
                        target_host=urlsplit(target).hostname
                        self.controller.store.event('http_redirect',{'method':method,'source_host':urlsplit(current).hostname,
                            'status':r.status_code,'target_host':target_host,'target_path':urlsplit(target).path,
                            'query_omitted':True})
                        if target_host != allowed_host:
                            if not any(target_host.endswith('.'+suffix) or target_host==suffix for suffix in redirect_suffixes):
                                r.close()
                                raise PolicyError('Cross-domain redirect blocked')
                            headers={k:v for k,v in (headers or {}).items() if k.lower() not in ('authorization','cookie')}
                        if current.startswith('https:') and not target.startswith('https:'):
                            r.close()
                            raise PolicyError('TLS downgrade blocked')
                        r.close(); current=target; params=None
                        continue
                    if not r.ok:
                        message=r.text[:2000]
                        self.controller.store.event('http_access_error',{'method':method,'url':current,'status':r.status_code,
                            'headers':{k:v for k,v in r.headers.items() if k.lower() in ('server','content-type','retry-after','www-authenticate','x-ratelimit-remaining','x-ratelimit-reset')},'body_excerpt':message})
                        status=self.controller.record(service,r.status_code,r.headers,message)
                        code=r.status_code;r.close()
                        if status=='RATE_LIMITED':
                            v=self.controller.state(service)
                            raise RequestDeferred(service,v.get('next_request_at'),v.get('restriction','RATE_LIMITED'))
                        if status=='TRANSIENT_FAILURE' and attempt<self.s.integer('MAX_RETRIES',2):
                            time.sleep(min(2**attempt,8));break
                        raise FetchError(status,f'HTTP {code}; check resource sharing and credentials')
                    data=bytearray()
                    for part in r.iter_content(65536):
                        data.extend(part)
                        if len(data)>self.s.integer('MAX_RESPONSE_BYTES',25000000):
                            r.close(); raise FetchError('PARTIAL','Response size limit reached')
                    r._content=bytes(data); r._content_consumed=True; r.close()
                    self.controller.record(service,r.status_code,r.headers)
                    control=r.headers.get('Cache-Control','').lower()
                    if cache and method=='GET' and not any(k.lower()=='authorization' for k in (headers or {})) and 'no-store' not in control and 'private' not in control:
                        age=re.search(r'max-age=(\d+)',control)
                        ttl=min(int(age[1]) if age else self.s.integer('HTTP_CACHE_TTL_SECONDS',300),86400)
                        if ttl>0:self.controller.store.cache_set(key,{'status':r.status_code,'url':r.url,
                            'headers':{k:v for k,v in r.headers.items() if k.lower() not in ('set-cookie','content-encoding','content-length')},
                            'body':base64.b64encode(r.content).decode(),'expires_at':time.time()+ttl})
                    return r
                else:
                    raise FetchError('FAILED','Redirect limit reached')
            except (requests.RequestException,OSError) as exc:
                self.controller.record(service,None,network_error=True)
                if attempt>=self.s.integer('MAX_RETRIES',3):
                    raise FetchError('NETWORK_ERROR',type(exc).__name__) from None
                time.sleep(min(2**attempt,8))
        raise FetchError('FAILED','Retry limit reached')


class ScopePolicy:
    def __init__(self,root, grants=None):
        self.root=canonical(root)
        self.grants=grants or {source_key(root): {'url':self.root,'parent':None,'reason':'root'}}

    def allows(self,url):
        return source_key(url) in self.grants

    def grant_link(self,parent,url,reason='explicit_link'):
        if not self.allows(parent):
            raise PolicyError('Parent is outside scope')
        u=canonical(url)
        root_host=urlsplit(self.root).hostname
        parent_host=urlsplit(parent).hostname
        h=urlsplit(u).hostname
        # Company-host child pages, or explicitly linked supported document platforms.
        supported=notion_id(u) or (h=='docs.google.com' and re.match(r'^/(spreadsheets|document)/d/[^/]+',urlsplit(u).path))
        supported=supported or (h=='drive.google.com' and ('/file/d/' in u or '/folders/' in u or 'id=' in u))
        supported=supported or (h=='github.com' and bool(urlsplit(u).path.strip('/')))
        supported=supported or h=='calendar.google.com' or h==root_host
        attachment=bool(re.search(r'\.(pdf|png|jpe?g|webp)(?:$|\?)',u,re.I))
        if not supported and not attachment:
            raise PolicyError('Unrelated external website excluded')
        # External documents cannot expand into arbitrary additional external websites.
        if parent_host != root_host and not supported and not attachment:
            raise PolicyError('External expansion denied')
        key=source_key(u)
        entry=self.grants.setdefault(key,{'url':u,'parent':source_key(parent),'reason':reason})
        observation={'url':u,'parent':source_key(parent),'reason':reason}
        observations=entry.setdefault('observations',[])
        if observation not in observations:observations.append(observation)
        views=entry.setdefault('view_ids',[])
        for view in parse_qs(urlsplit(u).query).get('v',[]):
            if view not in views:views.append(view)
        return u
