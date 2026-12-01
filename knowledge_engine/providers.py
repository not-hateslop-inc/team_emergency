import json
import time
import uuid
from abc import ABC, abstractmethod
from pathlib import Path
from openai import OpenAI
from .storage import digest, now
from .requests_control import RequestController, RequestDeferred
from .costs import input_price_ceiling,usage_cost,reservation_cost
import httpx


def error_classification_message(response):
    # Read only structured error codes; never send request bodies or keys to logs.
    if response.status_code!=429:return ''
    try:
        response.read();error=response.json().get('error',{})
        return ' '.join(str(error.get(k,'')) for k in ('code','type')) if isinstance(error,dict) else ''
    except (ValueError,TypeError,AttributeError):return ''


class BudgetStop(RuntimeError):
    pass


class ProcessingDenied(RuntimeError):
    pass


class LLMProvider(ABC):
    @abstractmethod
    def generate(self,messages,**kwargs): ...
    @abstractmethod
    def structured_generate(self,messages,schema,**kwargs): ...
    @abstractmethod
    def call_tools(self,messages,tools,**kwargs): ...
    @abstractmethod
    def analyze_image(self,image,prompt,**kwargs): ...
    @abstractmethod
    def healthcheck(self): ...


class UsageTracker:
    def response_cost(self,value):
        from .costs import usage_cost
        return usage_cost(value,self.pricing(value['model']))[0]

    def __init__(self,s,store,state):
        self.s,self.store,self.state=s,store,state
        self.usage=state.setdefault('usage',{'calls':0,'input_tokens':0,'output_tokens':0,'estimated_cost_usd':0.0,'cache_hits':0,'errors':0})
        events=store.events('api_usage')
        self.usage.update(actual_input_tokens=sum(x['value'].get('input_tokens',0) for x in events),
            actual_output_tokens=sum(x['value'].get('output_tokens',0) for x in events),
            estimated_actual_cost_usd=sum(self.response_cost(x['value']) for x in events),successful_calls=len(events))
        self.usage.setdefault('failed_calls',self.usage.get('errors',0))
        errors=store.events('api_error')
        self.usage['errors']=max(self.usage.get('errors',0),len(errors))
        self.usage['failed_calls']=max(self.usage.get('failed_calls',0),len(errors))
        ledger=store.events('api_attempt')
        if ledger:
            before=ledger[0]['value'].get('before',{'calls':0,'input_tokens':0,'output_tokens':0,'estimated_cost_usd':0})
            active=None;completed={};attempts=[];pending_legacy=[];failed_ids=set()
            for event in store.events():
                if event['kind']=='api_attempt':
                    active=event['value'].get('attempt_id',str(len(attempts)));attempts.append((active,event['value']))
                    if not event['value'].get('attempt_id'):pending_legacy.append((active,event['value'].get('purpose')))
                elif event['kind']=='api_usage' and active is not None:
                    usage=event['value'];identity=usage.get('attempt_id')
                    if not identity:
                        match=next((p for p in pending_legacy if p[1]==usage.get('purpose')),None)
                        if match:identity=match[0];pending_legacy.remove(match)
                    if identity is not None:completed[identity]=usage
                elif event['kind']=='api_error':
                    identity=event['value'].get('attempt_id') or active
                    if identity is not None:failed_ids.add(identity)
            inputs=before['input_tokens'];outputs=before['output_tokens'];cost=before['estimated_cost_usd']
            pending=0
            for attempt_id,attempt in attempts:
                actual=completed.get(attempt_id)
                inputs+=actual['input_tokens'] if actual else attempt['reserved_input_tokens']
                outputs+=actual['output_tokens'] if actual else attempt['reserved_output_tokens']
                from .costs import reservation_cost
                cost+=self.response_cost(actual) if actual else reservation_cost(attempt,self.pricing(attempt['model']))
                if not actual:pending+=1
            self.usage.update(calls=before['calls']+len(ledger),input_tokens=inputs,output_tokens=outputs,
                estimated_cost_usd=cost,unknown_or_failed_reserved_calls=pending)
            self.usage['unknown_reserved_calls']=sum(identity not in completed and identity not in failed_ids for identity,_ in attempts)
            self.usage['failed_reserved_calls']=sum(identity not in completed and identity in failed_ids for identity,_ in attempts)
            # Legacy overlapping processes did not attach IDs. All actual usage events
            # remain authoritative; unmatched reservations stay conservative, not billed.
            self.usage['calls']=max(self.usage['calls'],len(events))
            self.usage['input_tokens']=max(inputs,self.usage['actual_input_tokens'])
            self.usage['output_tokens']=max(outputs,self.usage['actual_output_tokens'])
            self.usage['estimated_cost_usd']=max(cost,self.usage['estimated_actual_cost_usd'])

    def pricing(self,model,embedding=False):
        p=self.s.path('MODEL_PRICING_PATH','./config/model_pricing.json')
        prices=json.loads(p.read_text(encoding='utf-8')) if p.exists() else {}
        item=prices.get('models',{}).get(model)
        if not item or not item.get('source_url') or not item.get('verified_at'):
            raise BudgetStop(f'Verified pricing required for {model}: config/model_pricing.json')
        if float(item.get('input',-1))<0 or (not embedding and float(item.get('output',-1))<0):
            raise BudgetStop('Invalid model price configuration')
        return item

    def reserve(self,model,input_bound,output_bound=0,embedding=False,purpose='unspecified'):
        price=self.pricing(model,embedding)
        from .costs import input_price_ceiling
        cost=(input_bound*input_price_ceiling(price)+output_bound*float(price.get('output',0)))/1e6
        if self.usage['calls']>=self.s.integer('MAX_LLM_CALLS_PER_RUN',500):
            raise BudgetStop('API call limit reached')
        if self.usage['input_tokens']+self.usage['output_tokens']+input_bound+output_bound>self.s.integer('MAX_TOTAL_TOKENS_PER_RUN',2000000):
            raise BudgetStop('Token limit reached')
        if self.usage['estimated_cost_usd']+cost>self.s.number('MAX_API_COST_USD_PER_RUN',10):
            raise BudgetStop('Estimated cost limit reached')
        before={k:self.usage[k] for k in ('calls','input_tokens','output_tokens','estimated_cost_usd')}
        self.usage['calls']+=1
        # Persist a conservative reservation before the network call. Failed calls retain it.
        self.usage['input_tokens']+=input_bound
        self.usage['output_tokens']+=output_bound
        self.usage['estimated_cost_usd']+=cost
        self.store.save_run(self.state)
        attempt_id=uuid.uuid4().hex
        self.store.event('api_attempt',{'purpose':purpose,'model':model,'reserved_input_tokens':input_bound,
            'reserved_output_tokens':output_bound,'reserved_cost_usd':cost,'attempt':self.usage['calls'],'before':before,'attempt_id':attempt_id,
            'input_price_ceiling':input_price_ceiling(price)})
        return input_bound,output_bound,cost,price,attempt_id

    def finish(self,reservation,usage,model,purpose,elapsed):
        ib,ob,cost,price,attempt_id=reservation
        i=getattr(usage,'input_tokens',getattr(usage,'prompt_tokens',0))
        o=getattr(usage,'output_tokens',0)
        from .costs import usage_cost
        input_details=getattr(usage,'input_tokens_details',None)
        input_details=input_details.model_dump() if hasattr(input_details,'model_dump') else (input_details if isinstance(input_details,dict) else {})
        actual,basis=usage_cost({'input_tokens':i,'output_tokens':o,'input_tokens_details':input_details},price)
        self.usage['input_tokens']+=i-ib
        self.usage['output_tokens']+=o-ob
        self.usage['estimated_cost_usd']+=actual-cost
        self.usage['actual_input_tokens']+=i;self.usage['actual_output_tokens']+=o
        self.usage['estimated_actual_cost_usd']+=actual;self.usage['successful_calls']+=1
        details=getattr(usage,'output_tokens_details',None)
        self.store.event('api_usage',dict(model=model,purpose=purpose,input_tokens=i,output_tokens=o,
                                         estimated_cost_usd=actual,seconds=elapsed,success=True,
                                         input_tokens_details=input_details,cost_estimation_basis=basis,
                                         reasoning_tokens=getattr(details,'reasoning_tokens',0),attempt_id=attempt_id))
        self.store.save_run(self.state)


class OpenAIProvider(LLMProvider):
    def __init__(self,s,store,state):
        self.s,self.store,self.state=s,store,state
        self.tracker=UsageTracker(s,store,state)
        self.controller=RequestController(s,store)
        key=s.get('LLM_API_KEY') or s.get('OPENAI_API_KEY')
        if not key:
            raise ProcessingDenied('OPENAI_API_KEY or LLM_API_KEY is required')
        self.client=OpenAI(api_key=key,base_url=s.get('LLM_BASE_URL') or None,
            timeout=s.integer('LLM_TIMEOUT_SECONDS',180),max_retries=0,
            http_client=httpx.Client(event_hooks={'request':[self._before_http],'response':[self._after_http]}))

    def _before_http(self,request):self.controller.admit('openai')
    def _after_http(self,response):
        # Headers classify rate limits without exposing response content or credentials.
        self.controller.record('openai',response.status_code,dict(response.headers),message=error_classification_message(response))

    def admission(self):
        v=self.controller.state('openai')
        if v['circuit']=='OPEN' and (v.get('next_request_at') is None or v['next_request_at']>time.time()):
            raise RequestDeferred('openai',v.get('next_request_at'),v.get('restriction','RATE_LIMITED'),v['status'])

    def consent(self):
        if not self.s.flag('ALLOW_EXTERNAL_LLM_PROCESSING'):
            raise ProcessingDenied('External processing disabled: ALLOW_EXTERNAL_LLM_PROCESSING=false')

    def sanitize(self,value):
        import re
        text=self.s.redact(json.dumps(value,ensure_ascii=False))
        if not self.s.flag('ALLOW_SENSITIVE_DATA_TO_LLM'):
            text=re.sub(r'[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}', '[EMAIL]',text)
            text=re.sub(r'\b(?:01[016789][- ]?\d{3,4}[- ]?\d{4}|\d{6}[- ]?[1-4]\d{6})\b','[PERSONAL_ID]',text)
        return json.loads(text)

    def _payload(self,messages,role='default',schema=None,tools=None,company_data=True,**kwargs):
        if company_data:
            self.consent()
        model=self.s.model(role)
        if not model:
            raise ProcessingDenied(f'Configure LLM_{role.upper()}_MODEL or LLM_DEFAULT_MODEL')
        safe=self.sanitize(messages)
        self.admission()
        if len(json.dumps(safe,ensure_ascii=False).encode())>250000:
            raise BudgetStop('Context exceeds conservative short-context bound; split the analysis input')
        payload=dict(model=model,input=safe,store=False,service_tier='default',max_output_tokens=self.s.integer('MAX_OUTPUT_TOKENS',4000))
        if schema:
            payload['max_output_tokens']=self.s.integer('LLM_STRUCTURED_MAX_OUTPUT_TOKENS',8000)
        effort=self.s.get('OPENAI_REASONING_EFFORT')
        if effort:
            payload['reasoning']={'effort':effort}
        if tools is not None:
            payload['tools']=tools
            payload['parallel_tool_calls']=False
        if kwargs.get('service_tier','default')!='default':
            raise ProcessingDenied('Configured cost accounting requires the standard service tier')
        if kwargs.get('prompt_cache_options',{}).get('ttl','30m')!='30m':
            raise ProcessingDenied('Configured reservations require the default 30m cache-write lifetime')
        payload.update(kwargs)
        # Bytes upper-bound text tokens conservatively; include schema and tool declarations.
        bound=len(json.dumps([safe,tools,schema.model_json_schema() if schema else None],ensure_ascii=False).encode())+2048
        if bound>250000:
            raise BudgetStop('Input and schema exceed short-context pricing bound; split input before calling')
        if schema:payload['text']={'format':{'type':'json_schema','name':schema.__name__,'schema':schema.model_json_schema(),'strict':True}}
        return payload,bound

    def _request(self,messages,role='default',purpose='generate',schema=None,tools=None,company_data=True,**kwargs):
        payload,bound=self._payload(messages,role,schema,tools,company_data,**kwargs)
        model=payload['model']
        reservation=self.tracker.reserve(model,bound,payload['max_output_tokens'],purpose=purpose)
        start=time.monotonic()
        try:
            result=self.client.responses.create(**payload)
            self.tracker.finish(reservation,result.usage,model,purpose,time.monotonic()-start)
            return result
        except Exception as exc:
            self.tracker.usage['errors']+=1
            self.tracker.usage['failed_calls']+=1
            self.store.event('api_error',dict(purpose=purpose,type=type(exc).__name__,detail=self.s.redact(str(exc)),attempt_id=reservation[-1]))
            self.store.save_run(self.state)
            raise

    def generate(self,messages,**kwargs):
        return self._request(messages,**kwargs).output_text

    def _structured_key(self,messages,schema,role,purpose):
        return 'structured:v3:'+digest(json.dumps([messages,schema.model_json_schema(),self.s.model(role),purpose,
                             self.s.get('OPENAI_REASONING_EFFORT'),self.s.get('LLM_BASE_URL'),
                             self.s.flag('ALLOW_SENSITIVE_DATA_TO_LLM')],ensure_ascii=False,sort_keys=True))

    def structured_generate(self,messages,schema,role='default',purpose='structured',company_data=True):
        key=self._structured_key(messages,schema,role,purpose)
        if company_data:
            self.consent()
        cached=self.store.cache_get(key) if self.s.flag('ENABLE_LLM_CACHE',True) else None
        if cached is not None:
            self.tracker.usage['cache_hits']+=1
            return schema.model_validate(cached)
        r=self._request(messages,role,purpose,schema=schema,company_data=company_data)
        return self._parse_structured(r,schema,key,purpose)

    def _parse_structured(self,r,schema,key,purpose):
        if getattr(r,'status','completed')!='completed':
            self.store.event('structured_error',{'purpose':purpose,'status':r.status,'detail':'Response incomplete; no automatic regeneration'})
            raise RuntimeError('Incomplete structured response; usage recorded, checkpoint retained')
        try:parsed=schema.model_validate_json(r.output_text)
        except Exception as exc:
            self.store.event('structured_error',{'purpose':purpose,'type':type(exc).__name__})
            raise RuntimeError('Structured schema validation failed; no automatic regeneration') from None
        if self.s.flag('ENABLE_LLM_CACHE',True):
            self.store.cache_set(key,parsed.model_dump())
        return parsed

    def _worker_response(self,payload):
        # Workers own their SQLite connection and HTTP client. They never save Run
        # state, reserve budgets, or finish usage; the parent remains the sole writer.
        from .storage import Store
        from openai import APIConnectionError
        local=Store(self.s,self.store.run_id);controller=RequestController(self.s,local)
        def before(request):controller.admit('openai')
        def after(response):controller.record('openai',response.status_code,dict(response.headers),message=error_classification_message(response))
        try:
            with OpenAI(api_key=self.s.get('LLM_API_KEY') or self.s.get('OPENAI_API_KEY'),
                    base_url=self.s.get('LLM_BASE_URL') or None,timeout=self.s.integer('LLM_TIMEOUT_SECONDS',180),
                    max_retries=0,http_client=httpx.Client(event_hooks={'request':[before],'response':[after]})) as client:
                return client.responses.create(**payload)
        except APIConnectionError:
            controller.record('openai',None,network_error=True);raise
        finally:local.db.close()

    def structured_many(self,messages_list,schema,role='document',purpose='document_analysis',company_data=True):
        """Yield (input index, parsed result, exception), with bounded paid requests.

        Cache/budget/checkpoint writes stay on the caller thread. All completions
        carry reservation IDs, so out-of-order responses reconcile correctly.
        """
        from concurrent.futures import ThreadPoolExecutor,as_completed
        if company_data:self.consent()
        pending=[]
        for index,messages in enumerate(messages_list):
            key=self._structured_key(messages,schema,role,purpose)
            cached=self.store.cache_get(key) if self.s.flag('ENABLE_LLM_CACHE',True) else None
            if cached is not None:
                self.tracker.usage['cache_hits']+=1;yield index,schema.model_validate(cached),None
            else:pending.append((index,messages,key))
        limit=max(1,min(3,self.s.integer('LLM_MAX_CONCURRENCY',3)))
        with ThreadPoolExecutor(max_workers=limit) as pool:
            while pending:
                group_limit=limit if self.controller.state('openai')['circuit']=='CLOSED' else 1
                group=[(item,*self._payload(item[1],role,schema=schema,company_data=company_data)) for item in pending[:group_limit]]
                price=self.tracker.pricing(self.s.model(role));u=self.tracker.usage
                token_limit=self.s.integer('MAX_TOTAL_TOKENS_PER_RUN',2000000)
                if purpose=='document_analysis':token_limit-=self.s.integer('DOCUMENT_ANALYSIS_SYNTHESIS_TOKEN_RESERVE',0)
                def fits(items):
                    return (u['calls']+len(items)<=self.s.integer('MAX_LLM_CALLS_PER_RUN',500)
                        and u['input_tokens']+u['output_tokens']+sum(b+p['max_output_tokens'] for _,p,b in items)<=token_limit
                        and u['estimated_cost_usd']+sum((b*input_price_ceiling(price)+p['max_output_tokens']*float(price['output']))/1e6 for _,p,b in items)<=self.s.number('MAX_API_COST_USD_PER_RUN',10))
                while len(group)>1 and not fits(group):group.pop()
                if not fits(group) and purpose=='document_analysis':
                    raise BudgetStop('Document analysis allowance reached; unprocessed chunks retained for incremental analysis')
                futures={}
                for item,payload,bound in group:
                    reservation=self.tracker.reserve(payload['model'],bound,payload['max_output_tokens'],purpose=purpose)
                    started=time.monotonic();futures[pool.submit(self._worker_response,payload)]=(item,payload,reservation,started)
                del pending[:len(group)]
                fatal=None
                for future in as_completed(futures):
                    (index,_,key),payload,reservation,started=futures[future]
                    try:
                        result=future.result()
                    except Exception as exc:
                        fatal=exc
                        u['errors']+=1;u['failed_calls']+=1
                        self.store.event('api_error',{'purpose':purpose,'type':type(exc).__name__,'detail':self.s.redact(str(exc)),'attempt_id':reservation[-1]})
                        self.store.save_run(self.state);yield index,None,exc;continue
                    self.tracker.finish(reservation,result.usage,payload['model'],purpose,time.monotonic()-started)
                    try:parsed=self._parse_structured(result,schema,key,purpose)
                    except RuntimeError as exc:yield index,None,exc;continue
                    yield index,parsed,None
                if fatal is not None:raise fatal

    def call_tools(self,messages,tools,**kwargs):
        return self._request(messages,tools=tools,**kwargs)

    def analyze_image(self,image,prompt,**kwargs):
        self.consent()
        if not image.startswith('data:image/'):
            raise ProcessingDenied('Vision accepts locally fetched data images only')
        return self._request([{'role':'user','content':[{'type':'input_text','text':prompt},
            {'type':'input_image','image_url':image}]}],role='vision',**kwargs).output_text

    def healthcheck(self):
        model=self.s.model()
        if not model:
            raise ProcessingDenied('Model not configured')
        return self.client.models.retrieve(model)

    def embed(self,texts):
        self.consent()
        if self.s.get('EMBEDDING_PROVIDER','openai')!='openai':
            raise ProcessingDenied('Embedding provider is unsupported')
        model=self.s.get('EMBEDDING_MODEL','text-embedding-3-small')
        safe=self.sanitize(texts)
        keys=['embedding:v2:'+digest(json.dumps([model,self.s.get('LLM_BASE_URL'),text],ensure_ascii=False)) for text in safe]
        values=[self.store.cache_get(key) if self.s.flag('ENABLE_EMBEDDING_CACHE',True) else None for key in keys]
        for i,value in enumerate(values):
            if value is None and self.s.flag('ENABLE_EMBEDDING_CACHE',True):
                legacy=digest(json.dumps(['embedding',model,self.s.get('LLM_BASE_URL'),[safe[i]]],ensure_ascii=False))
                previous=self.store.cache_get(legacy)
                if previous:values[i]=previous[0];self.store.cache_set(keys[i],values[i])
        missing=[i for i,value in enumerate(values) if value is None]
        self.tracker.usage['cache_hits']+=len(values)-len(missing)
        if not missing:return values
        self.admission()
        reservation=self.tracker.reserve(model,sum(len(safe[i].encode()) for i in missing)+128,embedding=True,purpose='embedding')
        start=time.monotonic()
        client=self.client
        if self.s.get('EMBEDDING_API_KEY'):
            client=OpenAI(api_key=self.s.get('EMBEDDING_API_KEY'),timeout=60,max_retries=0,
                http_client=httpx.Client(event_hooks={'request':[self._before_http],'response':[self._after_http]}))
        try:
            r=client.embeddings.create(model=model,input=[safe[i] for i in missing])
            self.tracker.finish(reservation,r.usage,model,'embedding',time.monotonic()-start)
            vectors=[v.embedding for v in sorted(r.data,key=lambda item:item.index)]
            if len(vectors)!=len(missing):raise RuntimeError('Embedding batch length mismatch')
            for i,vector in zip(missing,vectors):values[i]=vector
            if self.s.flag('ENABLE_EMBEDDING_CACHE',True):
                for i in missing:self.store.cache_set(keys[i],values[i])
            return values
        except Exception:
            self.tracker.usage['errors']+=1
            self.tracker.usage['failed_calls']+=1
            self.store.save_run(self.state)
            raise
