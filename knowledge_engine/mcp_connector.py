"""Notion Streamable HTTP client with SDK PKCE/OAuth and a read-only tool allowlist."""
import asyncio
from contextlib import AsyncExitStack
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import re
from pathlib import Path
from urllib.parse import parse_qs,urlsplit
import webbrowser
import httpx
from mcp import ClientSession
from mcp.client.auth import OAuthClientProvider
from mcp.client.streamable_http import streamablehttp_client
from mcp.shared.auth import OAuthClientMetadata,OAuthToken,OAuthClientInformationFull
from .requests_control import RequestController
from .security import PolicyError,FetchError,public_addresses,source_key
from .storage import atomic_json
from .run_lock import RunLock,RunBusy


class WindowsTokenStorage:
    """DPAPI binds encrypted tokens to the current Windows user; never exposes tokens to UI."""
    def __init__(self,path):self.path=Path(path)
    def load(self):
        if not self.path.exists():return {}
        import win32crypt
        return json.loads(win32crypt.CryptUnprotectData(self.path.read_bytes(),None,None,None,0)[1].decode())
    def save(self,value):
        import win32crypt
        self.path.parent.mkdir(parents=True,exist_ok=True)
        data=win32crypt.CryptProtectData(json.dumps(value).encode(),'Org intelligence Notion OAuth',None,None,None,0)
        self.path.write_bytes(data)
    async def get_tokens(self):
        value=self.load().get('tokens');return OAuthToken.model_validate(value) if value else None
    async def set_tokens(self,tokens):
        value=self.load();value['tokens']=tokens.model_dump(mode='json');self.save(value)
    async def get_client_info(self):
        value=self.load().get('client');return OAuthClientInformationFull.model_validate(value) if value else None
    async def set_client_info(self,client_info):
        value=self.load();value['client']=client_info.model_dump(mode='json');self.save(value)
    def clear_tokens(self):
        value=self.load();value.pop('tokens',None);self.save(value)


class NotionMCPConnector:
    def __init__(self,s,scope,store):
        self.s,self.scope,self.store=s,scope,store
        self.controller=RequestController(s,store)
        self.url=s.get('NOTION_MCP_URL','https://mcp.notion.com/mcp')
        if self.url!='https://mcp.notion.com/mcp':raise PolicyError('Only the verified official Notion MCP endpoint is enabled')
        self.storage=WindowsTokenStorage(s.path('NOTION_MCP_TOKEN_FILE','./secrets/notion_mcp.dpapi'))
        self.allowed={'notion-fetch','notion-search','fetch','search','notion-query-data-sources','query-data-sources','query_data_sources'} & set(s.get('MCP_READ_ONLY_TOOLS',['notion-fetch','notion-search','fetch','search']))

    async def _session(self,operation,interactive=False):
        if not interactive and not await self.storage.get_tokens():
            raise FetchError('WAITING_FOR_AUTH','Run main.py mcp-auth; Notion OAuth authorization is required')
        received={};server=None
        if interactive:
            class Handler(BaseHTTPRequestHandler):
                def do_GET(self):
                    values=parse_qs(urlsplit(self.path).query)
                    received.update({k:v[0] for k,v in values.items()})
                    self.send_response(200);self.end_headers();self.wfile.write(b'Authorization received. Return to the terminal.')
                def log_message(self,*args):pass
            server=HTTPServer(('127.0.0.1',0),Handler);server.timeout=1
        redirect=f'http://127.0.0.1:{server.server_port if server else 8766}/callback'
        info=await self.storage.get_client_info()
        if info and info.redirect_uris:redirect=str(info.redirect_uris[0])
        async def redirect_handler(url):
            if not interactive:raise FetchError('WAITING_FOR_AUTH','Refresh failed; run main.py mcp-auth')
            webbrowser.open(url)
        async def callback():
            if not server:raise FetchError('WAITING_FOR_AUTH','Interactive authorization required')
            while not received:await asyncio.to_thread(server.handle_request)
            if received.get('error'):raise FetchError('ACCESS_DENIED','OAuth authorization was declined')
            issuer=received.get('iss')
            if issuer and issuer!='https://mcp.notion.com':raise PolicyError('Unexpected OAuth issuer')
            return received.get('code',''),received.get('state')
        # Reuse the stored redirect port on subsequent interactive authorization.
        if server and info and info.redirect_uris:
            port=urlsplit(redirect).port
            if port!=server.server_port:
                server.server_close();server=HTTPServer(('127.0.0.1',port),Handler);server.timeout=1
        auth=OAuthClientProvider(server_url=self.url,client_metadata=OAuthClientMetadata(
            client_name='Organizational Intelligence Read-only',redirect_uris=[redirect],
            grant_types=['authorization_code','refresh_token'],response_types=['code'],token_endpoint_auth_method='none'),
            storage=self.storage,redirect_handler=redirect_handler,callback_handler=callback,
            timeout=self.s.number('MCP_AUTH_TIMEOUT_SECONDS',180))
        async def before(request):
            if request.url.host!='mcp.notion.com':raise PolicyError('OAuth/MCP HTTP host is outside official endpoint')
            public_addresses(request.url.host,443);self.controller.admit('notion_mcp')
        async def after(response):self.controller.record('notion_mcp',response.status_code,dict(response.headers))
        def factory(headers=None,timeout=None,auth=None):
            return httpx.AsyncClient(headers=headers,timeout=timeout or 60,auth=auth,follow_redirects=False,
                event_hooks={'request':[before],'response':[after]})
        try:
            async with asyncio.timeout(self.s.number('MCP_AUTH_TIMEOUT_SECONDS',180)):
                async with streamablehttp_client(self.url,auth=auth,httpx_client_factory=factory,terminate_on_close=False) as (read,write,_):
                    async with ClientSession(read,write) as session:
                        initialized=await session.initialize()
                        return await operation(session,initialized)
        finally:
            if server:server.server_close()

    def _run(self,operation,interactive=False):
        # Refresh tokens rotate: serialize the whole connection, including OAuth,
        # across Runs using the same encrypted token file.
        lock=RunLock(self.storage.path.with_suffix('.lock'))
        try:lock.acquire()
        except RunBusy:raise FetchError('TRANSIENT_FAILURE','Another Run is using this MCP connection; retry later') from None
        try:return asyncio.run(self._session(operation,interactive))
        except Exception as exc:
            if 'invalid_grant' in str(exc).lower():
                self.storage.clear_tokens()
                raise FetchError('WAITING_FOR_AUTH','Notion OAuth grant expired or was revoked; run main.py mcp-auth') from None
            raise
        finally:lock.release()

    async def _tools(self,session):
        tools=[];cursor=None;seen=set()
        while True:
            page=await session.list_tools(cursor=cursor);tools.extend(page.tools)
            cursor=page.nextCursor
            if not cursor:break
            if cursor in seen:raise FetchError('PARTIAL','Repeated MCP tools pagination cursor')
            seen.add(cursor)
        return [t for t in tools if t.name in self.allowed and not (t.annotations and t.annotations.readOnlyHint is False)]

    def authenticate(self):
        async def operation(session,initialized):
            tools=await self._tools(session)
            return {'status':'READY','transport':'streamable_http','protocol_version':initialized.protocolVersion,
                    'read_only_tools':[t.name for t in tools]}
        return self._run(operation,interactive=True)

    def healthcheck(self):
        async def operation(session,initialized):
            tools=await self._tools(session)
            return {'status':'READY','read_only_tools':[t.name for t in tools],'full_database_verified':False}
        return self._run(operation)

    def fetch(self,url):
        if not self.scope.allows(url):raise PolicyError('MCP source is not in the observed root scope')
        async def operation(session,initialized):
            tools=await self._tools(session);tool=next((t for t in tools if t.name in ('notion-fetch','fetch')),None)
            if not tool:raise FetchError('UNSUPPORTED','Server did not expose approved read-only notion-fetch')
            props=tool.inputSchema.get('properties',{})
            key='id' if 'id' in props else ('url' if 'url' in props else None)
            if not key:raise FetchError('UNSUPPORTED','Unexpected notion-fetch input schema')
            result=await session.call_tool(tool.name,{key:url})
            if result.isError:raise FetchError('ACCESS_DENIED','MCP fetch returned an error; result not treated as source content')
            raw=result.model_dump(mode='json');entity=self.entity(raw)
            text=entity.get('text','')
            views=list(dict.fromkeys(re.findall(r'view://[a-f0-9-]{36}',text)))
            query=next((t for t in tools if t.name in ('notion-query-data-sources','query-data-sources','query_data_sources')),None)
            raw['observed_views']=views;raw['view_results']=[]
            if query and views:
                if 'data' not in query.inputSchema.get('properties',{}):
                    raw['query_status']='UNSUPPORTED_QUERY_SCHEMA'
                else:
                    for view in views:
                        raw['view_results'].append(await self.query_view(session,query.name,view))
                    raw['query_status']='VISIBLE_VIEW_PAGINATION_ONLY' if all(v['status']=='VISIBLE_VIEW_LISTING_COMPLETE' for v in raw['view_results']) else 'PARTIAL_VIEW_QUERY'
            elif views:raw['query_status']='READ_ONLY_QUERY_TOOL_UNAVAILABLE'
            return raw
        raw=self._run(operation)
        from .connectors import document
        from .schemas import Segment
        entity=self.entity(raw);text=entity.get('text','')
        doc=document(url,'notion',entity.get('title') or url,json.dumps(raw,ensure_ascii=False),[Segment(location='mcp:content',text=text)],
            connector='notion_mcp',public=False,views=raw.get('observed_views',[]),view_results=raw.get('view_results',[]),
            query_status=raw.get('query_status'),completeness={'status':'COMPLETENESS_UNKNOWN','full_database_verified':False})
        if entity.get('metadata',{}).get('type')=='database':doc.document_type='database'
        for result in raw.get('view_results',[]):
            for row in result['rows']:
                candidate=row.get('url')
                from .security import notion_id
                if candidate and notion_id(candidate) and candidate not in doc.outgoing_links:doc.outgoing_links.append(candidate)
        doc.processing_status='PARTIAL';return doc

    @staticmethod
    def entity(raw):
        if isinstance(raw.get('structuredContent'),dict):return raw['structuredContent']
        text='\n'.join(x.get('text','') for x in raw.get('content',[]) if x.get('type')=='text')
        try:
            value=json.loads(text)
            if isinstance(value,dict):return value
        except ValueError:pass
        return {'text':text}

    async def query_view(self,session,tool,view):
        # The view identifier must have been returned by fetch. No SQL, filters,
        # mutations or model-generated source identifiers enter this call.
        rows=[];cursor=None;seen=set();pages=[]
        while True:
            data={'mode':'view','view_url':view,'page_size':100,'archive_status':'active'}
            if cursor:data['start_cursor']=cursor
            response=await session.call_tool(tool,{'data':data})
            raw=response.model_dump(mode='json');pages.append(raw)
            if response.isError:return {'view':view,'status':'QUERY_ERROR','rows':rows,'pages':pages,'record_bodies_verified':False}
            value=self.entity(raw);batch=value.get('results',value.get('rows',value.get('pages')))
            if not isinstance(batch,list):return {'view':view,'status':'UNSUPPORTED_RESPONSE_SCHEMA','rows':rows,'pages':pages,'record_bodies_verified':False}
            rows.extend(row for row in batch if isinstance(row,dict))
            if value.get('has_more') is False:return {'view':view,'status':'VISIBLE_VIEW_LISTING_COMPLETE','rows':rows,'pages':pages,'record_bodies_verified':False}
            if 'has_more' not in value:return {'view':view,'status':'COMPLETENESS_UNKNOWN','rows':rows,'pages':pages,'record_bodies_verified':False}
            cursor=value.get('next_cursor')
            if not cursor or cursor in seen:return {'view':view,'status':'PARTIAL_PAGINATION','rows':rows,'pages':pages,'record_bodies_verified':False}
            seen.add(cursor)
