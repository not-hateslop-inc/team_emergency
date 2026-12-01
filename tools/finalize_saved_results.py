"""Finalize saved results without company downloads or LLM requests."""
from pathlib import Path
import json
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from config import Settings
from knowledge_engine.service import Engine
from knowledge_engine.storage import Store,atomic_json,now
from knowledge_engine.providers import UsageTracker
from knowledge_engine.analysis_reuse import restore_cited_tasks
from knowledge_engine.export import export_run


def main():
    s=Settings(overrides={'LOCAL_ONLY':'true'});manifest=json.loads((s.path('OUTPUT_DIR','./outputs')/'extraction_snapshot.json').read_text(encoding='utf-8'))
    if manifest.get('merge_pending'):raise RuntimeError('Merge the completed snapshot first')
    engine=Engine(s,run_id=manifest['parent_run'],resume=True)
    try:
        snapshot=Store(s,manifest['snapshot_run']).load_run()
        finalized=engine.state.setdefault('completed_snapshot_finalizations',{})
        result=({'restored_as_partial':[],'rejected':[],'paid_calls':0} if manifest['snapshot_run'] in finalized
            else restore_cited_tasks(engine.store,engine.state,snapshot,manifest['snapshot_run']))
        finalized[manifest['snapshot_run']]=now()
        if manifest['snapshot_run'] not in engine.state.setdefault('merged_cache_hit_snapshots',{}):
            hits=snapshot.get('usage',{}).get('cache_hits',0)
            engine.state['usage']['cache_hits']+=hits;engine.state['merged_cache_hit_snapshots'][manifest['snapshot_run']]=hits
        UsageTracker(s,engine.store,engine.state)
        # A restored task starts with no valid review fingerprint. Only a
        # subsequent exact-context review/cache result can close this marker.
        from knowledge_engine.analysis import validate_tasks,citation_excerpts
        from knowledge_engine.storage import digest
        from pathlib import Path
        docs={d.source_id:d for d in engine.store.documents()}
        checks={c['task_id']:c for c in validate_tasks(engine.state['tasks'],list(docs.values()))}
        instruction=(Path(__file__).resolve().parents[1]/'knowledge_engine/prompts/evidence_validation.md').read_text(encoding='utf-8')
        for task in engine.state['tasks']:
            marker=engine.state.get('task_source_version_review',{}).get(task['task_id'])
            if not marker or marker.get('independent_semantic_revalidation')!='PENDING':continue
            fingerprint=digest(json.dumps([task,citation_excerpts(task,docs),checks[task['task_id']],s.model('validation'),s.get('OPENAI_REASONING_EFFORT'),instruction],ensure_ascii=False,sort_keys=True))
            if engine.state.get('review_fingerprints',{}).get(task['task_id'])==fingerprint:
                marker.update(independent_semantic_revalidation='COMPLETED_FOR_CURRENT_CITED_EVIDENCE',
                    verdict=engine.state['reviews'][task['task_id']]['verdict'],review_context_verified_at=now())
        # Keep historical evidence, while separating recovered failures from
        # current blockers. An API success says nothing about remaining balance.
        successes=engine.store.events('api_usage');latest=max((e['at'] for e in successes),default='')
        credit_errors=[e['at'] for e in engine.store.events('api_error') if 'credit_balance_exhausted' in e['value'].get('detail','')]
        limitations=[]
        for value in engine.state['limitations']:
            if value=='API call limit reached' and engine.store.events('execution_guard_adjustment') and engine.state['usage']['calls']<s.integer('MAX_LLM_CALLS_PER_RUN'):
                engine.state.setdefault('resolved_limitations',[]).append({'limitation':value,'at':now(),
                    'evidence':'Internal request-count guard adjusted; user monetary/token ceilings preserved; subsequent standard-table requests completed'})
            elif value.startswith('Context exceeds conservative short-context bound') and len(engine.state.get('standard_task_profiles',{}))==len(engine.state['tasks']) and engine.state['tasks']:
                engine.state.setdefault('resolved_limitations',[]).append({'limitation':value,'at':now(),
                    'evidence':'Standard profile input split into size-bounded batches; every current task profile retained'})
            elif value.startswith('ValueError: Automatic redefinition failed citation checks') and engine.state.get('autonomous_definition_quarantine') and any(e.get('adopted') for e in engine.state.get('task_reorganization_history',[])):
                engine.state.setdefault('resolved_limitations',[]).append({'limitation':value,'at':now(),
                    'evidence':'Unverified fact withheld as UNKNOWN; original generated fact preserved separately; adopted replacement independently reviewed'})
            elif 'SETTINGS_RELOAD' in value and engine.store.events('settings_reload_completed'):
                engine.state.setdefault('resolved_limitations',[]).append({'limitation':value,'at':now(),
                    'evidence':'Settings reload completed without cancelling in-flight requests; successful later requests retained'})
            elif value.startswith('ValueError: Redefinition failed deterministic') and engine.store.events('cached_task_revision_recovered'):
                engine.state.setdefault('resolved_limitations',[]).append({'limitation':value,'at':now(),
                    'evidence':'Exact quote location repaired in the same source; cached generated revision reused and independently reviewed'})
            elif 'CACHE_WRITE_PRICING_REVIEW' in value and engine.store.events('pricing_review_completed'):
                engine.state.setdefault('resolved_limitations',[]).append({'limitation':value,'at':now(),
                    'evidence':'Default cache-write pricing reconciled and new successful API Usage retains actual cache-write token details'})
            elif 'credit_balance_exhausted' in value and credit_errors and latest>max(credit_errors):
                engine.state.setdefault('resolved_limitations',[]).append({'limitation':value,'at':now(),
                    'evidence':'Subsequent real API responses succeeded; remaining account balance is unknown'})
            elif value not in limitations:limitations.append(value)
        engine.state['limitations']=limitations
        from knowledge_engine.analysis import analysis_chunks,document_analysis_spec
        block=engine.state.get('budget_block')
        budget_waiting=bool(block and all(s.number(key)<=value for key,value in block['approved_limits'].items()))
        for doc in engine.store.documents():
            if doc.metadata.get('connector')=='github_external_readme':
                from urllib.parse import urlsplit
                verified=len(urlsplit(doc.url).path.strip('/').split('/'))==2
                doc.metadata['requested_resource_body_verified']=verified
                if not verified:
                    doc.processing_status='PARTIAL'
                    doc.metadata['completeness']={'status':'PARTIAL','scope':'external_repository_readme_only','requested_linked_path_body_verified':False}
                engine.store.put(doc)
            if doc.access_status!='FETCHED' or not doc.metadata.get('public') or doc.analysis_status.startswith('EXCLUDED'):continue
            chunks=list(analysis_chunks(doc,s,engine.state))
            matched=sum(c['chunk_id'] in engine.state['analyses'] for c in chunks)
            current=sum(engine.state['analyses'].get(c['chunk_id'],{}).get('fingerprint')==document_analysis_spec(c,s,engine.state)[0] for c in chunks)
            desired='ANALYZED' if chunks and current==len(chunks) else ('PARTIAL' if matched else ('PENDING_BUDGET' if budget_waiting else 'PENDING_REVIEW'))
            if doc.analysis_status!=desired:
                doc.analysis_status=desired
                doc.metadata['analysis_pending_reason']=('New content or changed analysis context remains; the next paid request cannot fit the approved budget reservation' if budget_waiting else 'Pending incremental document analysis') if desired!='ANALYZED' else ''
                engine.store.put(doc)
            engine.state.setdefault('analysis_accounting',{})[doc.source_id]={
                **engine.state.get('analysis_accounting',{}).get(doc.source_id,{}),'status':desired,
                'chunks':matched,'current_context_chunks':current,
                'work_signals':sum(len(engine.state['analyses'][c['chunk_id']]['result']['task_signals']) for c in chunks if c['chunk_id'] in engine.state['analyses'])}
        if budget_waiting:
            engine.state['status']='PARTIAL';engine.state['phase']='WAITING_FOR_BUDGET'
            engine.state['completion_note']='The next paid request does not fit the remaining approved budget reservation: '+block['reason']+'. Definitions, independent reviews, pending candidates and zero-call drafts are separate.'
        engine.discovery.checkpoint();export_run(s,engine.store,engine.state)
        result.update(run_id=engine.store.run_id,usage=engine.state['usage'],tasks=len(engine.state['tasks']))
        atomic_json(s.path('OUTPUT_DIR','./outputs')/'saved_results_finalization.json',result)
        print(json.dumps({'tasks':result['tasks'],'restored_as_partial':len(result['restored_as_partial']),'paid_calls':0}))
    finally:engine.close()


if __name__=='__main__':main()
