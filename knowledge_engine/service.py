import json
import uuid
from .storage import Store, now
from .security import ScopePolicy
from .connectors import ConnectorRouter
from .discovery import DiscoveryController
from .providers import BudgetStop, ProcessingDenied
from api_registry import APIRegistry
from .run_lock import RunLock


class Engine:
    def __init__(self,s,root=None,run_id=None,resume=False,headed=None):
        self.s=s
        self.store=Store(s,run_id)
        if resume:
            self.store.run_id=run_id or self.store.latest()
            if not self.store.run_id:raise ValueError('No saved run found')
            self.lock=RunLock(s.path('DATA_DIR','./data')/'locks'/(self.store.run_id+'.lock')).acquire()
            self.state=self.store.load_run()
            if self.state.get('parent_run'):
                # A child analysis Run shares the approved parent allowance.
                # Enforce this even when launched directly through CLI/UI.
                from config import Settings
                approved=Settings();parent=Store(s,self.state['parent_run']).load_run() or {}
                used=parent.get('usage',{})
                for key,spent in [('MAX_TOTAL_TOKENS_PER_RUN',used.get('input_tokens',0)+used.get('output_tokens',0)),
                    ('MAX_LLM_CALLS_PER_RUN',used.get('calls',0)),('MAX_API_COST_USD_PER_RUN',used.get('estimated_cost_usd',0))]:
                    s.values[key]=str(max(0,min(s.number(key),approved.number(key)-spent)))
                # Token/call settings are integral; keep their existing interface.
                for key in ('MAX_TOTAL_TOKENS_PER_RUN','MAX_LLM_CALLS_PER_RUN'):s.values[key]=str(int(float(s.values[key])))
            self.state['effective_settings']=s.public()
        else:
            rid=now().replace(':','').replace('-','').split('.')[0]+'_'+uuid.uuid4().hex[:8]
            self.store.run_id=rid
            self.lock=RunLock(s.path('DATA_DIR','./data')/'locks'/(rid+'.lock')).acquire()
            self.state={'run_id':rid,'root_url':root or s.get('ROOT_URL'),'created_at':now(),
                'phase':'INITIALIZED','status':'INITIALIZED','queue':[],'visited':[],'edges':[],
                'limitations':[],'references':[],'analyses':{},'tasks':[],'organization':None,'reviews':{},
                'settings':s.public(),'models':{r:s.model(r) for r in ('default','discovery','document','analysis','validation','vision')}}
        self.scope=ScopePolicy(self.state['root_url'],self.state.get('grants'))
        from .analysis_scope import apply_analysis_scope
        apply_analysis_scope(s,self.store,self.state)
        self.router=ConnectorRouter(s,self.scope,self.store,headed)
        self.provider=None
        if s.flag('ALLOW_EXTERNAL_LLM_PROCESSING'):
            try:self.provider=APIRegistry.llm(s,self.store,self.state)
            except ProcessingDenied as exc:self.state['limitations'].append(str(exc))
        self.discovery=DiscoveryController(s,self.store,self.state,self.scope,self.router,self.provider)
        if not resume:self.discovery.enqueue(self.state['root_url'])

    def paid_budget_checkpoint(self):
        block=self.state.get('budget_block')
        if block and all(self.s.number(key)<=value for key,value in block['approved_limits'].items()):
            raise BudgetStop('Saved budget checkpoint: the pending paid request cannot fit the approved allowance; use collection or zero-call reuse until the budget is explicitly changed')

    def run(self,command='run',retry_failed=False):
        try:
            manifest=self.s.path('OUTPUT_DIR','./outputs')/'extraction_snapshot.json'
            if command in ('run','resume','analyze','redefine') and manifest.exists():
                active=json.loads(manifest.read_text(encoding='utf-8'))
                if not active.get('merge_pending') and active.get('snapshot_run')==self.store.run_id:
                    raise ProcessingDenied('This analysis snapshot is already merged; continue the parent Run instead')
                if active.get('merge_pending') and active.get('parent_run')==self.store.run_id:
                    raise ProcessingDenied('Saved analysis snapshot is pending merge; finish/merge it before starting another paid parent analysis')
            self.state['status']='RUNNING'
            if retry_failed:
                failed=[d for d in self.store.documents() if d.access_status!='FETCHED']
                for d in failed:
                    if d.source_id in self.state['visited']:self.state['visited'].remove(d.source_id)
                    self.discovery.enqueue(d.url)
            if command in ('run','discover','resume') and not self.s.flag('LOCAL_ONLY'):
                self.discovery.drain()
                from .analysis_scope import apply_analysis_scope
                apply_analysis_scope(self.s,self.store,self.state)
                if self.provider and command!='discover' and not self.s.flag('TASK_FOCUS_MODE'):
                    self.paid_budget_checkpoint()
                    from .analysis import AnalysisPipeline
                    pipeline=AnalysisPipeline(self.s,self.store,self.state,self.provider,self.discovery)
                    pipeline.run(extract_only=True)
                    for _ in range(self.s.integer('MAX_SEMANTIC_DISCOVERY_ROUNDS',5)):
                        before={(d.source_id,d.content_hash) for d in self.store.documents() if d.access_status=='FETCHED'}
                        for doc in self.store.documents():
                            if doc.access_status=='FETCHED' and not doc.analysis_status.startswith('EXCLUDED'):self.discovery.semantic(doc)
                        if not self.state['queue']:break
                        self.discovery.drain()
                        after={(d.source_id,d.content_hash) for d in self.store.documents() if d.access_status=='FETCHED'}
                        if before==after:break
                        pipeline.run(extract_only=True)
            if command in ('run','analyze','resume'):
                from .analysis import AnalysisPipeline
                if self.provider:
                    self.paid_budget_checkpoint()
                    pipeline=AnalysisPipeline(self.s,self.store,self.state,self.provider,self.discovery)
                    if self.s.get('INCREMENTAL_SOURCE_IDS',None) and self.state.get('analyses'):
                        pipeline.run(extract_only=True)
                        from .cached_synthesis import include_incremental_candidates
                        include_incremental_candidates(pipeline,self.s.get('INCREMENTAL_SOURCE_IDS'))
                    if self.s.flag('SYNTHESIS_ONLY') or (self.s.flag('TASK_FOCUS_MODE') and self.state.get('analyses')):
                        pipeline.run_cached_synthesis()
                    else:
                        pipeline.run(extract_only=True)
                        # Local mode still resolves natural-language references with saved evidence.
                        if self.s.flag('LOCAL_ONLY'):
                            for doc in self.store.documents():
                                if doc.access_status=='FETCHED' and not doc.analysis_status.startswith('EXCLUDED'):
                                    self.discovery.semantic(doc)
                        pipeline.run()
                        if self.s.flag('TASK_FOCUS_MODE') and self.state.get('tasks'):pipeline.run_cached_synthesis()
                else:self.state['limitations'].append('AI analysis was not run: external processing not authorized or provider unavailable')
            if command=='redefine':
                self.paid_budget_checkpoint()
                if not self.provider:raise ProcessingDenied('Redefinition requires an authorized provider')
                from .analysis import AnalysisPipeline
                from .task_revision import redefine_selected
                pipeline=AnalysisPipeline(self.s,self.store,self.state,self.provider,self.discovery)
                redefine_selected(pipeline,self.s.get('TASK_REVISION_IDS'),self.s.get('TASK_REVISION_INSTRUCTION'))
            if command=='validate':
                from .analysis import validate_tasks
                self.state['evidence_validation']=validate_tasks(self.state['tasks'],self.store.documents())
            docs=self.store.documents()
            from .references import resolve_references
            resolve_references(self.state,docs)
            incomplete=any(d.processing_status in ('PARTIAL','COMPLETENESS_UNKNOWN') or d.access_status!='FETCHED' or
                (d.platform=='notion' and d.document_type=='database' and not d.metadata.get('completeness',{}).get('database_total_verified')) for d in docs)
            if command in ('run','resume','analyze','redefine'):
                incomplete=incomplete or any(d.access_status=='FETCHED' and not d.analysis_status.startswith(('ANALYZED','EXCLUDED')) for d in docs)
                incomplete=incomplete or any(r.get('evidence_status')!='RESOLVED' for r in self.state['references'])
                incomplete=incomplete or any(self.state['reviews'].get(t['task_id'],{}).get('verdict')!='SUPPORTED' for t in self.state['tasks'])
                incomplete=incomplete or any(c['metadata_issues'] or any(f['issues'] for f in c['fields'].values()) for c in self.state.get('evidence_validation',[]))
            self.state['status']='PARTIAL' if incomplete or self.state['queue'] or self.state['limitations'] or not self.state['organization'] else 'COMPLETED'
        except (BudgetStop,ProcessingDenied) as exc:
            self.state['status']='BLOCKED'
            if isinstance(exc,BudgetStop):
                self.state['resume_phase']=self.state['phase'];self.state['phase']='WAITING_FOR_BUDGET'
                if str(exc) in ('Token limit reached','Estimated cost limit reached','API call limit reached'):
                    self.state['budget_block']={'reason':str(exc),'approved_limits':{key:self.s.number(key) for key in
                        ('MAX_TOTAL_TOKENS_PER_RUN','MAX_API_COST_USD_PER_RUN','MAX_LLM_CALLS_PER_RUN')}}
            self.state['limitations'].append(self.s.redact(str(exc)))
        except KeyboardInterrupt:
            self.state['status']='PARTIAL';self.state['limitations'].append('Interrupted; resume uses saved queue')
        except Exception as exc:
            quota=self.provider.controller.state('openai') if self.provider and hasattr(self.provider,'controller') else {}
            self.state['status']='BLOCKED' if quota.get('status')=='WAITING_FOR_BILLING' else 'PARTIAL'
            if self.state['status']=='BLOCKED':self.state['phase']='WAITING_FOR_CREDITS'
            self.state['limitations'].append(self.s.redact(type(exc).__name__+': '+str(exc)))
            self.store.event('pipeline_error',{'type':type(exc).__name__,'detail':self.s.redact(str(exc))})
        finally:
            self.discovery.checkpoint()
            from .export import export_run
            export_run(self.s,self.store,self.state)
            self.close()
        return self.state

    def close(self):
        if hasattr(self,'router'):self.router.close()
        if hasattr(self,'lock'):self.lock.release()

    def __del__(self):
        try:self.close()
        except Exception:pass
