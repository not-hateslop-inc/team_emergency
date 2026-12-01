"""Persistent service-wide admission, retry deadlines and circuit breakers."""
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import json
import time
import hashlib
from functools import wraps
from urllib.parse import urlsplit
from .run_lock import RunLock,RunBusy

API_QUOTA_CODES={'credit_balance_exhausted','insufficient_quota','project_spend_limit_exceeded',
    'organization_spend_limit_exceeded','organization_usage_limit_exceeded'}


def service_serialized(method):
    """Serialize admission/counter mutations across processes for one service."""
    @wraps(method)
    def wrapped(self,service,*args,**kwargs):
        path=self.s.path('DATA_DIR','./data')/'locks'/('requests_'+hashlib.sha256(service.encode()).hexdigest()[:24]+'.lock')
        lock=RunLock(path);started=time.monotonic()
        while True:
            try:lock.acquire();break
            except RunBusy:
                if time.monotonic()-started>15:raise RequestDeferred(service,self.clock()+15,'controller_busy','TRANSIENT_FAILURE')
                time.sleep(.02)
        try:return method(self,service,*args,**kwargs)
        finally:lock.release()
    return wrapped


def service_for(url):
    p=urlsplit(url);host=p.hostname or ''
    if host=='api.notion.com':return 'notion_api'
    if host=='mcp.notion.com':return 'notion_mcp'
    if host.endswith('.notion.site') or host in ('notion.so','www.notion.so','app.notion.com','www.notion.com'):return 'notion_public'
    if host in ('api.github.com','github.com','raw.githubusercontent.com'):return 'github'
    if host=='api.openai.com':return 'openai'
    if 'calendar' in host or '/calendar/' in p.path or '/calendar/v3/' in p.path:return 'google_calendar'
    if host=='sheets.googleapis.com' or '/spreadsheets/' in p.path:return 'google_sheets'
    if host=='docs.googleapis.com' or '/document/' in p.path:return 'google_docs'
    if 'drive' in host or host.endswith('googleusercontent.com'):return 'google_drive'
    return 'web:'+host


def retry_deadline(headers,clock,default):
    h={k.lower():v for k,v in headers.items()}
    value=h.get('retry-after')
    if value:
        try:return clock+max(0,float(value))
        except (ValueError,TypeError):
            try:return max(clock,parsedate_to_datetime(value).timestamp())
            except (ValueError,TypeError,OverflowError):pass
    reset=h.get('x-ratelimit-reset')
    if reset and h.get('x-ratelimit-remaining')=='0':
        try:return max(clock,float(reset))+1
        except ValueError:pass
    return clock+default


class RequestDeferred(RuntimeError):
    status='RATE_LIMITED'
    def __init__(self,service,until,reason='circuit_open',status='RATE_LIMITED'):
        self.service=service;self.until=until;self.reason=reason
        self.status=status
        self.retry_after=max(0,(until or time.time()+3600)-time.time())
        super().__init__(f'{service}: {reason}; next_request_at={until if until else "manual authorization required"}')


class RequestController:
    def __init__(self,s,store,clock=None,sleep=None):
        self.s,self.store=s,store
        self.clock=clock or time.time;self.sleep=sleep or time.sleep
        self.db=store.db
        self.db.execute('CREATE TABLE IF NOT EXISTS request_services(service TEXT PRIMARY KEY,value TEXT NOT NULL)')
        self.db.commit()

    def state(self,service):
        row=self.db.execute('SELECT value FROM request_services WHERE service=?',(service,)).fetchone()
        return json.loads(row[0]) if row else {'service':service,'status':'READY','circuit':'CLOSED',
            'network_requests':0,'navigations':0,'cache_hits':0,'active_requests':0,'active_navigations':0,
            'consecutive_failures':0,'rate_limit_count':0,'last_status':None,'next_request_at':0,'next_navigation_at':0,
            'last_success_at':None,'last_failure_at':None,'recent_requests':[]}

    def save(self,value):
        self.db.execute('INSERT OR REPLACE INTO request_services VALUES (?,?)',(value['service'],json.dumps(value)))
        self.db.commit()

    @service_serialized
    def admit(self,service,navigation=False,subresource=False):
        now=self.clock();v=self.state(service)
        if v['circuit']=='OPEN':
            deadline=v.get('next_request_at')
            if deadline is None or now<deadline:raise RequestDeferred(service,deadline,v.get('restriction','circuit_open'),v['status'])
            v['circuit']='HALF_OPEN';v['status']='PROBING';v['probe_started_at']=now
        elif v['circuit']=='HALF_OPEN' and not subresource:
            # An abandoned process cannot permanently hold a probe lease.
            if now-v.get('probe_started_at',now)<self.s.integer('BROWSER_TIMEOUT_SECONDS',60)+60:
                raise RequestDeferred(service,now+60,'probe_already_running')
            v['probe_started_at']=now
        if navigation:
            if v['active_navigations']:
                if now-v.get('navigation_started_at',now)<self.s.integer('BROWSER_TIMEOUT_SECONDS',60)+120:
                    raise RequestDeferred(service,now+10,'navigation_already_running')
                v['active_navigations']=0
            delay=max(0,v.get('next_navigation_at',0)-now)
            if delay:
                if delay<=10:self.sleep(delay);now=self.clock()
                else:raise RequestDeferred(service,now+delay,'page_interval')
            v['navigations']+=1;v['active_navigations']=1;v['navigation_started_at']=now
        else:
            v['network_requests']+=1;v['active_requests']+=1
            v['recent_requests']=[t for t in v['recent_requests'] if now-t<60]+[now]
        self.save(v)

    @service_serialized
    def finish_navigation(self,service):
        v=self.state(service);v['active_navigations']=0
        interval=self.s.number('NOTION_MIN_PAGE_INTERVAL_SECONDS',8) if service=='notion_public' else 0
        v['next_navigation_at']=self.clock()+interval;self.save(v)

    @service_serialized
    def cache_hit(self,service):
        v=self.state(service);v['cache_hits']+=1;self.save(v)

    @service_serialized
    def record(self,service,status,headers=None,message='',network_error=False):
        now=self.clock();headers=headers or {};h={k.lower():str(v) for k,v in headers.items()}
        v=self.state(service);v['active_requests']=max(0,v['active_requests']-1);v['last_status']=status
        text=message.lower()
        limited=status==429 or (service=='github' and status==403 and
            (h.get('x-ratelimit-remaining')=='0' or 'rate limit' in text or 'abuse detection' in text or 'retry-after' in h))
        quota=next((code for code in sorted(API_QUOTA_CODES) if code in text),None) if service=='openai' and status==429 else None
        if quota:
            v.update(status='WAITING_FOR_BILLING',circuit='OPEN',last_failure_at=now,next_request_at=None,
                restriction=quota,retry_after=None)
            v['consecutive_failures']+=1;classification='WAITING_FOR_BILLING'
        elif limited:
            episode=v['circuit']!='OPEN' or v.get('restriction') not in ('RATE_LIMIT','PRIMARY_RATE_LIMIT','SECONDARY_RATE_LIMIT','REPEATED_RATE_LIMIT_MANUAL_REVIEW')
            if episode:v['rate_limit_count']+=1
            v['consecutive_failures']+=1
            default=min(self.s.number('REQUEST_MAX_BACKOFF_SECONDS',3600),
                self.s.number('REQUEST_BACKOFF_SECONDS',60)*2**min(v['rate_limit_count']-1,6))
            deadline=retry_deadline(h,now,default)
            if v['circuit']=='OPEN' and v.get('next_request_at'):deadline=max(deadline,v['next_request_at'])
            v.update(status='RATE_LIMITED',circuit='OPEN',last_failure_at=now,retry_after=h.get('retry-after'),
                next_request_at=deadline,restriction='PRIMARY_RATE_LIMIT' if h.get('x-ratelimit-remaining')=='0' else ('SECONDARY_RATE_LIMIT' if service=='github' and status==403 else 'RATE_LIMIT'))
            if v['rate_limit_count']>=self.s.integer('MAX_RATE_LIMIT_PROBES',3):
                v.update(next_request_at=None,restriction='REPEATED_RATE_LIMIT_MANUAL_REVIEW')
            classification='RATE_LIMITED'
        elif status==403 and service.startswith('notion') and ('1010' in text or 'challenge' in text or 'cf-mitigated' in h):
            v.update(status='ACCESS_DENIED',circuit='OPEN',next_request_at=None,restriction='ACCESS_POLICY',last_failure_at=now)
            classification='ACCESS_DENIED'
        elif status in (401,403,404):
            v['last_failure_at']=now;v['consecutive_failures']+=1
            classification='INVALID_CREDENTIALS' if status==401 else 'ACCESS_DENIED'
            v['status']='WAITING_FOR_AUTH' if status==401 else classification
        elif network_error or status in (408,500,502,503,504):
            v['consecutive_failures']+=1;v['last_failure_at']=now
            classification='NETWORK_ERROR' if network_error else 'TRANSIENT_FAILURE'
            if v['consecutive_failures']>=3:
                v.update(circuit='OPEN',status=classification,next_request_at=now+self.s.number('REQUEST_BACKOFF_SECONDS',60),restriction='CONSECUTIVE_FAILURES')
        elif status and status<400:
            classification='READY';v['last_success_at']=now;v['consecutive_failures']=0
            # An in-flight successful asset must never close a circuit opened by another 429.
            if v['circuit']=='HALF_OPEN':v.update(circuit='CLOSED',status='READY',next_request_at=0,restriction=None)
            if service=='github' and h.get('x-ratelimit-remaining')=='0':
                if v['circuit']!='OPEN':v['rate_limit_count']+=1
                v.update(circuit='OPEN',status='RATE_LIMITED',restriction='PRIMARY_RATE_LIMIT',
                    next_request_at=max(v.get('next_request_at') or 0,retry_deadline(h,now,self.s.number('REQUEST_BACKOFF_SECONDS',60))))
        else:classification='FAILED'
        self.save(v)
        self.store.event('network_response',{'service':service,'status':status,'classification':classification,
            'circuit':v['circuit'],'next_request_at':v.get('next_request_at'),'rate_headers':{k:x for k,x in h.items() if k in ('retry-after','x-ratelimit-limit','x-ratelimit-remaining','x-ratelimit-reset')}})
        return classification

    @service_serialized
    def retry_quota_once(self,service):
        value=self.state(service)
        if service!='openai' or value.get('restriction') not in API_QUOTA_CODES:
            raise ValueError('Only a known OpenAI billing quota can be explicitly rechecked')
        value.update(circuit='OPEN',next_request_at=self.clock(),status='WAITING_FOR_BILLING')
        self.save(value)
        self.store.event('quota_recheck_authorized',{'service':service,'restriction':value['restriction']})

    def snapshot(self):
        return [json.loads(row[0]) for row in self.db.execute('SELECT value FROM request_services ORDER BY service')]

    @service_serialized
    def cancel(self,service):
        v=self.state(service);v['active_requests']=max(0,v['active_requests']-1)
        v['cancelled_requests']=v.get('cancelled_requests',0)+1;self.save(v)

    @service_serialized
    def release_probe(self,service):
        v=self.state(service)
        if v['circuit']=='HALF_OPEN':v.update(circuit='OPEN',next_request_at=self.clock()+self.s.number('REQUEST_BACKOFF_SECONDS',60))
        self.save(v)
