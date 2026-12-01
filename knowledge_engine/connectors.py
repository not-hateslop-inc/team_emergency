"""Read-only source adapters. Public exports never silently substitute login HTML."""
import base64
import io
import json
import re
from urllib.parse import urlsplit, parse_qs, quote, urljoin
from bs4 import BeautifulSoup
from openpyxl import load_workbook
from .schemas import SourceDocument, Segment
from .security import SafeHTTP, FetchError, PolicyError, canonical, notion_id, source_key
from .storage import now, digest


def links_in(text):
    return list(dict.fromkeys(re.findall(r'https?://[^\s<>\"\]\)]+',text)))


def company_github_owners(scope):
    owners=set();direct_repositories=set()
    for grant in scope.grants.values():
        parsed=urlsplit(grant['url']);parts=parsed.path.strip('/').split('/')
        if parsed.hostname=='github.com' and grant.get('parent')==source_key(scope.root):
            if len(parts)==1:owners.add(parts[0].casefold())
            elif len(parts)==2:direct_repositories.add(parts[0].casefold())
    return owners or direct_repositories


class BaseConnector:
    def healthcheck(self):
        return {'status':'NOT_TESTED'}

    def can_handle(self,resource):
        raise NotImplementedError

    def fetch(self,resource):
        raise NotImplementedError

    def discover_children(self,resource):
        return resource.outgoing_links

    def extract_links(self,resource):
        return resource.outgoing_links

    def get_metadata(self,resource):
        return resource.metadata


def document(url,platform,title,raw,segments,**metadata):
    text='\n\n'.join(f'[{s.location}] {s.text}' for s in segments)
    return SourceDocument(source_id=source_key(url),url=canonical(url),platform=platform,title=title,
        raw_content=raw,normalized_content=text,segments=segments,metadata=metadata,
        outgoing_links=links_in(text),fetched_at=now(),content_hash=digest(text),
        access_status='FETCHED',processing_status='NORMALIZED')


class NotionAPIConnector(BaseConnector):
    def __init__(self,s,http):
        self.s,self.http=s,http
        self.headers={'Authorization':'Bearer '+s.get('NOTION_API_TOKEN'),
                      'Notion-Version':s.get('NOTION_API_VERSION','2026-03-11')}

    def api(self,path,method='GET',body=None,params=None):
        return self.http.request(method,'https://api.notion.com/v1/'+path,headers=self.headers,
                                 json=body,params=params,read_api=True).json()

    def paged(self,path,method='GET',body=None,params=None):
        cursor=None; seen=set()
        while True:
            data=dict((body if method=='POST' else params) or {}); data['page_size']=100
            if cursor:data['start_cursor']=cursor
            r=self.api(path,method,body=data if method=='POST' else None,params=data if method=='GET' else None)
            yield from r.get('results',[])
            if not r.get('has_more'):break
            cursor=r.get('next_cursor')
            if not cursor or cursor in seen:
                raise FetchError('PARTIAL','Notion repeated or missing pagination cursor')
            seen.add(cursor)

    def views(self,database_id):
        return [self.api('views/'+view['id']) for view in self.paged('views',params={'database_id':database_id})]

    def fetch(self,url):
        pid=notion_id(url)
        segments=[]; raw=[]; links=[]; relations=[]
        def purl(i):return f'https://{urlsplit(url).hostname}/{i.replace("-", "")}'
        try:
            page=self.api('pages/'+pid)
        except FetchError as exc:
            if exc.status!='ACCESS_DENIED':raise
            database=self.api('databases/'+pid)
            raw.append(database)
            title=''.join(x.get('plain_text','') for x in database.get('title',[]))
            segments.append(Segment(location='database:'+pid,text=json.dumps(database,ensure_ascii=False)))
            records=[];schemas=[]
            for ds in database.get('data_sources',[]):
                schema=self.api('data_sources/'+ds['id']);raw.append(schema)
                schemas.append(schema)
                for record in self.paged('data_sources/'+ds['id']+'/query','POST'):
                    raw.append(record);links.append(purl(record['id']))
                    records.append({'id':record['id'],'url':purl(record['id']),'properties':record.get('properties',{}),
                        'body_status':'METADATA_ONLY','data_source_id':ds['id']})
            doc=document(url,'notion',title,json.dumps(raw,ensure_ascii=False),segments,connector='notion_api',public=False)
            doc.document_type='database';doc.outgoing_links=list(dict.fromkeys(links))
            doc.metadata.update(data_source_ids=[x['id'] for x in database.get('data_sources',[])],
                database_id=pid,data_source_schemas=schemas,database_records=records,record_count=len(records),
                completeness={'status':'COMPLETE_VERIFIED','scope':'authorized_database_metadata_and_paginated_record_listing',
                    'record_bodies_verified':False,'record_count':len(set(links)),'api_version':self.headers['Notion-Version']})
            try:
                doc.metadata['views']=self.views(pid)
                doc.metadata['views_status']='AUTHORIZED_VIEW_LIST_COMPLETE'
            except FetchError as exc:
                if exc.status not in ('ACCESS_DENIED','UNSUPPORTED'):raise
                doc.metadata['views_status']=exc.status
                doc.metadata['view_error']='View metadata was not accessible; database listing scope is separate'
            return doc
        raw.append(page)
        props=page.get('properties',{})
        title=next((''.join(x.get('plain_text','') for x in p.get('title',[])) for p in props.values() if p.get('type')=='title'),pid)
        segments.append(Segment(location='page:'+pid,text=json.dumps(props,ensure_ascii=False)))
        for name,prop in props.items():
            if prop.get('type')=='relation':
                items=prop.get('relation',[])
                if prop.get('has_more'):
                    items=list(self.paged('pages/'+pid+'/properties/'+quote(prop['id'],safe='')))
                    items=[i.get('relation',i) for i in items]
                for item in items:
                    if item.get('id'):
                        links.append(purl(item['id']))
                        relations.append({'type':'REFERENCES','property':name,'target_url':purl(item['id']),'inferred':False})
        queue=[pid]; visited=set()
        while queue:
            bid=queue.pop(0)
            if bid in visited:continue
            visited.add(bid)
            for b in self.paged('blocks/'+bid+'/children'):
                raw.append(b);kind=b.get('type');content=b.get(kind,{})
                text=''.join(t.get('plain_text',t.get('text',{}).get('content','')) for t in content.get('rich_text',[]))
                segments.append(Segment(location='block:'+b['id'],text=text or json.dumps(content,ensure_ascii=False)))
                if kind in ('child_page','child_database'):links.append(purl(b['id']))
                if kind=='link_to_page':
                    target=content.get('page_id') or content.get('database_id')
                    if target:links.append(purl(target))
                for t in content.get('rich_text',[]):
                    mention=t.get('mention',{})
                    if mention.get('type') in ('page','database'):
                        links.append(purl(mention[mention['type']]['id']))
                if b.get('has_children') and kind not in ('child_page','child_database'):
                    queue.append(b['id'])
        doc=document(url,'notion',title,json.dumps(raw,ensure_ascii=False),segments,connector='notion_api',public=False)
        doc.outgoing_links=list(dict.fromkeys(links+links_in(json.dumps(raw,ensure_ascii=False))))
        doc.relations=relations;doc.created_at=page.get('created_time');doc.updated_at=page.get('last_edited_time')
        doc.metadata['properties']=props;doc.metadata['parent']=page.get('parent',{})
        if page.get('parent',{}).get('type') in ('database_id','data_source_id'):doc.document_type='database_record'
        doc.metadata['completeness']={'status':'COMPLETE_VERIFIED','scope':'authorized_page_blocks_and_paginated_relations',
            'api_version':self.headers['Notion-Version'],'relation_count':len(relations),'block_count':len(segments)-1}
        return doc


class GoogleConnector(BaseConnector):
    def __init__(self,s,http):
        self.s,self.http=s,http

    def auth_headers(self,scopes=None):
        mode=self.s.get('GOOGLE_AUTH_MODE','auto')
        credentials=None
        scopes=scopes or ['https://www.googleapis.com/auth/drive.readonly','https://www.googleapis.com/auth/spreadsheets.readonly',
                'https://www.googleapis.com/auth/documents.readonly','https://www.googleapis.com/auth/calendar.readonly']
        if mode in ('auto','service_account') and self.s.get('GOOGLE_APPLICATION_CREDENTIALS'):
            from google.oauth2 import service_account
            credentials=service_account.Credentials.from_service_account_file(self.s.get('GOOGLE_APPLICATION_CREDENTIALS'),scopes=scopes)
        elif mode in ('auto','oauth') and self.s.get('GOOGLE_OAUTH_TOKEN_FILE'):
            from google.oauth2.credentials import Credentials
            credentials=Credentials.from_authorized_user_file(self.s.get('GOOGLE_OAUTH_TOKEN_FILE'),scopes=scopes)
        if credentials:
            from google.auth.transport.requests import Request
            if not credentials.valid:credentials.refresh(Request())
            return {'Authorization':'Bearer '+credentials.token}
        return {}

    def sheets(self,url):
        sid=re.search(r'/d/([^/]+)',url)[1]
        headers=self.auth_headers(); key=self.s.get('GOOGLE_API_KEY')
        segments=[]; tabs=[]; values={}; formulas={}
        if headers or key:
            base='https://sheets.googleapis.com/v4/spreadsheets/'+sid
            params={'key':key} if key else {}
            meta=self.http.request('GET',base,headers=headers,params=params).json()
            for sheet in meta.get('sheets',[]):
                prop=sheet['properties'];name=prop['title'];tabs.append(prop)
                escaped="'"+name.replace("'","''")+"'"
                for render,target in [('UNFORMATTED_VALUE',values),('FORMULA',formulas)]:
                    data=self.http.request('GET',base+'/values/'+quote(escaped,safe=''),headers=headers,
                        params={**params,'valueRenderOption':render,'dateTimeRenderOption':'SERIAL_NUMBER'}).json()
                    target[name]=data.get('values',[])
                for i,row in enumerate(values[name],1):
                    segments.append(Segment(location=f'{name}!A{i}:row',text=json.dumps(row,ensure_ascii=False)))
            title=meta.get('properties',{}).get('title',sid)
            raw=json.dumps({'metadata':meta,'values':values,'formulas':formulas},ensure_ascii=False)
            public=not headers
            connector='google_sheets_api'
        else:
            response=self.http.request('GET',f'https://docs.google.com/spreadsheets/d/{sid}/export',
                params={'format':'xlsx'},redirect_suffixes=('googleusercontent.com',))
            if not response.content.startswith(b'PK'):
                raise FetchError('ACCESS_DENIED','Public XLSX export unavailable; Google API credentials may be required')
            base=self.http.controller.store.s.path('DATA_DIR','./data')/'artifacts'/str(self.http.controller.store.run_id)
            base.mkdir(parents=True,exist_ok=True)
            (base/(sid+'.xlsx')).write_bytes(response.content)
            wb=load_workbook(io.BytesIO(response.content),data_only=True)
            fw=load_workbook(io.BytesIO(response.content),data_only=False)
            for ws in wb.worksheets:
                tabs.append({'title':ws.title,'rows':ws.max_row,'columns':ws.max_column,'state':ws.sheet_state})
                values[ws.title]=[];formulas[ws.title]=[]
                for row in ws.iter_rows():
                    if not any(c.value is not None for c in row):continue
                    vals=[c.value.isoformat() if hasattr(c.value,'isoformat') else c.value for c in row]
                    values[ws.title].append(vals)
                    fvals=[fw[ws.title][c.coordinate].value for c in row]
                    formulas[ws.title].append([str(v) if not isinstance(v,(str,int,float,bool,type(None))) else v for v in fvals])
                    segments.append(Segment(location=f'{ws.title}!A{row[0].row}:{row[-1].column_letter}{row[0].row}',text=json.dumps(vals,ensure_ascii=False)))
            title=sid;public=True;connector='public_xlsx_export'
            raw=json.dumps({'tabs':tabs,'values':values,'formulas':formulas},ensure_ascii=False)
        doc=document(url,'google_sheets',title,raw,segments,connector=connector,public=public,tabs=tabs,
                        tab_count=len(tabs),formula_values_separate=True,column_headers={name:rows[0] for name,rows in values.items() if rows})
        if connector=='public_xlsx_export':doc.metadata['raw_artifact']=str(base/(sid+'.xlsx'))
        from .sheet_stats import annotate_sheet
        annotate_sheet(doc)
        return doc

    def docs(self,url):
        did=re.search(r'/d/([^/]+)',url)[1]
        headers=self.auth_headers()
        if headers:
            data=self.http.request('GET',f'https://docs.googleapis.com/v1/documents/{did}',headers=headers,
                params={'includeTabsContent':'true'}).json()
            segments=[]
            def walk(obj):
                if isinstance(obj,dict):
                    if 'textRun' in obj:
                        segments.append(Segment(location='index:'+str(obj.get('startIndex','?')),text=obj['textRun'].get('content','')))
                    for v in obj.values():walk(v)
                elif isinstance(obj,list):
                    for v in obj:walk(v)
            walk(data)
            return document(url,'google_docs',data.get('title',did),json.dumps(data,ensure_ascii=False),segments,connector='google_docs_api',public=False)
        r=self.http.request('GET',f'https://docs.google.com/document/d/{did}/export',params={'format':'txt'},redirect_suffixes=('googleusercontent.com',))
        if 'text/html' in r.headers.get('Content-Type',''):
            raise FetchError('ACCESS_DENIED','Google Docs returned HTML instead of document export')
        r.encoding='utf-8'
        return document(url,'google_docs',did,r.text,[Segment(location='paragraph:'+str(i),text=t) for i,t in enumerate(r.text.split('\n'),1) if t.strip()],connector='public_text_export',public=True)

    def drive(self,url):
        folder=re.search(r'/folders/([A-Za-z0-9_-]+)',url)
        if folder:return self.drive_folder(url,folder[1])
        match=re.search(r'/d/([^/]+)',url)
        fid=match[1] if match else parse_qs(urlsplit(url).query).get('id',[''])[0]
        if not fid:
            raise FetchError('UNSUPPORTED','Drive folder enumeration requires explicit folder-scoped API implementation')
        headers=self.auth_headers()
        if headers:
            data=self.http.request('GET',f'https://www.googleapis.com/drive/v3/files/{fid}',headers=headers,params={'alt':'media'}).content
        else:
            r=self.http.request('GET','https://drive.google.com/uc',params={'export':'download','id':fid},
                redirect_suffixes=('googleusercontent.com','drive.usercontent.google.com'))
            data=r.content
        if data.startswith(b'%PDF'):
            return parse_pdf(url,data,public=not headers)
        if data.startswith((b'\xff\xd8\xff',b'\x89PNG',b'GIF8')):
            mime='image/jpeg' if data.startswith(b'\xff\xd8') else ('image/png' if data.startswith(b'\x89PNG') else 'image/gif')
            doc=document(url,'image',fid,base64.b64encode(data).decode(),[],connector='drive_public_image',public=not headers,
                         raw_encoding='base64',mime_type=mime,image_analysis_status='NOT_TESTED',
                         limitations=['Image downloaded; no image interpretation claimed'])
            doc.processing_status='PARTIAL'
            return doc
        raise FetchError('UNSUPPORTED','Drive file is not a directly readable PDF; no confirmation/login bypass attempted')

    def drive_folder(self,url,fid):
        headers=self.auth_headers(['https://www.googleapis.com/auth/drive.metadata.readonly']);key=self.s.get('GOOGLE_API_KEY')
        if not headers and not key:
            raise FetchError('WAITING_FOR_AUTH','Drive folder listing needs an authorized read-only Drive API credential; anonymous folder UI may redirect to sign-in')
        params={'q':"'"+fid+"' in parents and trashed = false",'pageSize':100,
            'fields':'nextPageToken,incompleteSearch,files(id,name,mimeType,webViewLink,parents)',
            'supportsAllDrives':'true','includeItemsFromAllDrives':'true'}
        if key:params['key']=key
        files=[];incomplete=False
        while True:
            data=self.http.request('GET','https://www.googleapis.com/drive/v3/files',headers=headers,params=params).json()
            files.extend(data.get('files',[]));incomplete|=data.get('incompleteSearch',False)
            cursor=data.get('nextPageToken')
            if not cursor:break
            params['pageToken']=cursor
        doc=document(url,'google_drive',fid,json.dumps(files,ensure_ascii=False),
            [Segment(location='file:'+f['id'],text=json.dumps(f,ensure_ascii=False)) for f in files],
            connector='drive_folder_api',public=not headers,files=files,
            completeness={'status':'PARTIAL' if incomplete else 'COMPLETE_VERIFIED',
                'scope':'authorized_immediate_folder_listing','child_bodies_verified':False,'incomplete_search':incomplete})
        doc.document_type='folder';doc.outgoing_links=[]
        for f in files:
            mime=f['mimeType'];identifier=f['id']
            prefix={'application/vnd.google-apps.folder':'https://drive.google.com/drive/folders/',
                'application/vnd.google-apps.document':'https://docs.google.com/document/d/',
                'application/vnd.google-apps.spreadsheet':'https://docs.google.com/spreadsheets/d/'}.get(mime,'https://drive.google.com/file/d/')
            doc.outgoing_links.append(prefix+identifier)
        return doc

    def calendar(self,url):
        cid=parse_qs(urlsplit(url).query).get('src',[''])[0]
        start,end=self.s.get('CALENDAR_TIME_MIN'),self.s.get('CALENDAR_TIME_MAX')
        if not start or not end:
            from .calendar_data import infer_period
            period=infer_period(self.http.controller.store.documents())
            if not period:raise FetchError('NOT_CONFIGURED','Company date range could not be established; set calendar interval in config/system.json')
            start,end=period
        headers=self.auth_headers();key=self.s.get('GOOGLE_API_KEY')
        if not headers and not key:
            from .calendar_data import parse_ical
            try:
                response=self.http.request('GET','https://calendar.google.com/calendar/ical/'+quote(cid,safe='')+'/public/basic.ics')
            except FetchError as exc:
                if exc.status=='ACCESS_DENIED':raise FetchError('WAITING_FOR_AUTH','Public iCalendar feed is unavailable; use permitted Calendar API credentials') from None
                raise
            if b'BEGIN:VCALENDAR' not in response.content[:300]:raise FetchError('ACCESS_DENIED','Calendar feed did not return iCalendar content')
            data=parse_ical(response.content,start,end)
            return document(url,'google_calendar',data['title'],response.content.decode('utf-8-sig'),
                [Segment(location='event:'+e['uid']+'@'+e['start'],text=json.dumps(e,ensure_ascii=False)) for e in data['events']],
                connector='public_ical',public=True,time_min=start,time_max=end,interval_source='source_dates_or_config',
                completeness={'status':'COMPLETE_VERIFIED','scope':'public_feed_occurrences_in_interval'},event_count=len(data['events']))
        params={'timeMin':start,'timeMax':end,'singleEvents':'true','maxResults':2500}
        if key:params['key']=key
        events=[]
        while True:
            data=self.http.request('GET','https://www.googleapis.com/calendar/v3/calendars/'+quote(cid,safe='')+'/events',headers=headers,params=params).json()
            events+=data.get('items',[])
            token=data.get('nextPageToken')
            if not token:break
            params['pageToken']=token
        return document(url,'google_calendar',cid,json.dumps(events,ensure_ascii=False),
            [Segment(location='event:'+e['id'],text=json.dumps(e,ensure_ascii=False)) for e in events],
            connector='calendar_api',public=not headers,time_min=start,time_max=end)


def parse_pdf(url,data,public=True):
    import pymupdf
    pdf=pymupdf.open(stream=data,filetype='pdf')
    segments=[Segment(location=f'page:{i+1}',text=page.get_text()) for i,page in enumerate(pdf)]
    return document(url,'pdf',urlsplit(url).path.split('/')[-1],base64.b64encode(data).decode(),segments,
                    connector='pymupdf',public=public,raw_encoding='base64',page_count=len(pdf),
                    image_analysis_status='NOT_TESTED',limitations=['Scanned images require optional Vision analysis'])


class ConnectorRouter:
    def __init__(self,s,scope,store=None,headed=None):
        from .browser import NotionBrowserConnector
        self.s,self.scope,self.store=s,scope,store
        from .requests_control import RequestController
        from .storage import Store
        self.controller=RequestController(s,store or Store(s))
        self.http=SafeHTTP(s,self.controller)
        self.browser=NotionBrowserConnector(s,scope,store,headed,controller=self.controller)
        self.notion=NotionAPIConnector(s,self.http)
        self.google=GoogleConnector(s,self.http)
        self.mcp=None
        if s.flag('NOTION_MCP_ENABLED'):
            from .mcp_connector import NotionMCPConnector
            self.mcp=NotionMCPConnector(s,scope,store or self.controller.store)

    def close(self):
        self.browser.close()

    def fetch(self,url):
        if not self.scope.allows(url):raise PolicyError('Resource outside scope')
        host=urlsplit(url).hostname
        if notion_id(url):
            if self.s.get('NOTION_API_TOKEN'):
                # Do not switch connectors to evade a denied or rate-limited official request.
                return self.notion.fetch(url)
            if self.mcp:return self.mcp.fetch(url)
            if not self.s.flag('NOTION_ALLOW_PUBLIC_BROWSER_FALLBACK',True):
                raise FetchError('NOT_CONFIGURED','Public browser fallback disabled; configure authorized Notion API access')
            if self.s.flag('ENABLE_DYNAMIC_CRAWLING',True):
                return self.browser.fetch(url)
            raise FetchError('NOT_CONFIGURED','Notion token unavailable; enable public browser fallback')
        if host=='docs.google.com' and '/spreadsheets/' in url:
            if not self.s.flag('ENABLE_GOOGLE_SHEETS',True):raise FetchError('EXCLUDED','Sheets disabled')
            return self.google.sheets(url)
        if host=='docs.google.com' and '/document/' in url:
            if not self.s.flag('ENABLE_GOOGLE_DOCS',True):raise FetchError('EXCLUDED','Docs disabled')
            return self.google.docs(url)
        if host=='drive.google.com':return self.google.drive(url)
        if host=='calendar.google.com':return self.google.calendar(url)
        if host=='github.com':return self.github(url)
        r=self.http.request('GET',url)
        if r.content.startswith(b'%PDF'):return parse_pdf(url,r.content)
        soup=BeautifulSoup(r.text,'html.parser')
        for e in soup(['script','style','nav','footer']):e.decompose()
        text=soup.get_text('\n',strip=True)
        doc=document(url,'web',soup.title.string if soup.title else url,r.text,
            [Segment(location='line:'+str(i),text=t) for i,t in enumerate(text.split('\n'),1)],connector='static_html',public=True)
        doc.outgoing_links=list(dict.fromkeys(urljoin(url,e.get('href') or e.get('src')) for e in soup.select('a[href],iframe[src],embed[src]')))
        return doc

    def github(self,url):
        parts=urlsplit(url).path.strip('/').split('/')
        headers={'Accept':'application/vnd.github+json','X-GitHub-Api-Version':'2022-11-28'}
        if self.s.get('GITHUB_TOKEN'):headers['Authorization']='Bearer '+self.s.get('GITHUB_TOKEN')
        def api(path,params=None):return self.http.request('GET','https://api.github.com/'+path,headers=headers,params=params).json()
        owners=company_github_owners(self.scope)
        if parts[0].casefold() not in owners:
            if len(parts)<2:raise FetchError('EXCLUDED','External GitHub organization enumeration is outside the company corpus')
            owner,repo=parts[:2];value=api(f'repos/{owner}/{repo}/readme')
            text=base64.b64decode(value.get('content','')).decode('utf-8',errors='replace')
            doc=document(url,'github',owner+'/'+repo,json.dumps(value,ensure_ascii=False),
                [Segment(location=value.get('path','README')+'@'+value['sha'],text=text)],
                connector='github_external_readme',public=True,source_role='external_software_reference',
                requested_resource_body_verified=len(parts)==2,content_url=value.get('html_url'),
                completeness={'status':'VISIBLE_CONTENT_COMPLETE' if len(parts)==2 else 'PARTIAL','scope':'external_repository_readme_only'},
                analysis_exclusion_reason='External software reference; README retained, repository code is outside company work evidence')
            if len(parts)>2:doc.processing_status='PARTIAL'
            doc.outgoing_links=[];doc.analysis_status='EXCLUDED_EXTERNAL_REFERENCE';return doc
        if len(parts)==1:
            repos=[];p=1
            while True:
                batch=api('orgs/'+parts[0]+'/repos',{'per_page':100,'page':p})
                repos+=batch
                if len(batch)<100:break
                p+=1
            doc=document(url,'github',parts[0],json.dumps(repos,ensure_ascii=False),
                [Segment(location='repository:'+r['full_name'],text=r['html_url']) for r in repos],connector='github_org_api',public=True)
            doc.outgoing_links=[r['html_url'] for r in repos];return doc
        owner,repo=parts[:2];base=f'repos/{owner}/{repo}'
        meta=api(base);commit=api(base+'/commits/'+quote(meta['default_branch'],safe=''))['sha']
        tree=api(base+'/git/trees/'+commit,{'recursive':1})
        if tree.get('truncated'):raise FetchError('PARTIAL','GitHub recursive tree truncated; subtree enumeration required')
        checkpoint_key='github_progress:'+owner+'/'+repo+'@'+commit
        checkpoint=self.http.controller.store.cache_get(checkpoint_key) or {'files':[],'excluded':[]}
        files=checkpoint['files'];excluded=checkpoint['excluded']
        completed={f['path'] for f in files}
        segments=[Segment(location=f'{f["path"]}@{commit}',text=f['content']) for f in files]
        for f in tree.get('tree',[]):
            path=f['path']
            if path in completed:continue
            if f['type']!='blob':continue
            if any(p in path.split('/') for p in ('node_modules','.git','dist','build','vendor')) or f.get('size',0)>self.s.integer('GITHUB_MAX_FILE_BYTES',1000000):
                excluded.append({'path':path,'reason':'generated_or_oversize'});continue
            if not re.search(r'\.(md|txt|csv|py|js|ts|json|yaml|yml)$',path,re.I):
                excluded.append({'path':path,'reason':'unsupported_or_binary'});continue
            try:blob=api(base+'/git/blobs/'+f['sha'])
            except Exception:
                self.http.controller.store.cache_set(checkpoint_key,{'files':files,'excluded':excluded})
                if files:
                    partial=document(url,'github',owner+'/'+repo,json.dumps(files,ensure_ascii=False),segments,
                        connector='github_api',public=not meta.get('private',True),commit=commit,excluded=excluded,
                        completeness={'status':'PARTIAL','reason':'REMOTE_FILE_FETCH_INCOMPLETE'})
                    partial.processing_status='PARTIAL';self.http.controller.store.put(partial)
                raise
            content=base64.b64decode(blob['content']).decode('utf-8',errors='replace')
            files.append({'path':path,'sha':f['sha'],'content':content})
            segments.append(Segment(location=f'{path}@{commit}',text=content))
            self.http.controller.store.cache_set(checkpoint_key,{'files':files,'excluded':excluded})
        return document(url,'github',owner+'/'+repo,json.dumps(files,ensure_ascii=False),segments,
            connector='github_api',public=not meta.get('private',True),commit=commit,excluded=excluded,
            completeness={'status':'COMPLETE_VERIFIED','scope':'supported_text_files_at_commit','file_count':len(files)},
            limitations=['Issues and pull requests are not collected in this MVP'])
