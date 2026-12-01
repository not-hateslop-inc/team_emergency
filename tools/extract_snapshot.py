"""Incremental extraction on an immutable source snapshot, then a locked merge.

The live collector is the sole writer of the parent Run. This worker owns a
different Run and only calls the authorized LLM; it never fetches company URLs.
"""
import argparse
import copy
import json
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from config import Settings
from knowledge_engine.storage import Store,now,atomic_json
from knowledge_engine.run_lock import RunLock
from knowledge_engine.providers import UsageTracker
from knowledge_engine.service import Engine
from knowledge_engine.analysis import AnalysisPipeline
from knowledge_engine.export import export_run


def main():
    sys.stdout.reconfigure(encoding='utf-8',errors='replace')
    parser=argparse.ArgumentParser();parser.add_argument('--merge',action='store_true');parser.add_argument('--analyze',action='store_true')
    parser.add_argument('--retry-api-quota',action='store_true');args=parser.parse_args()
    s=Settings();parent=Store(s,'20261127T023017_c616a71e');original=parent.load_run()
    manifest=s.path('OUTPUT_DIR','./outputs')/'extraction_snapshot.json'
    if args.analyze:
        info=json.loads(manifest.read_text(encoding='utf-8'))
        if not info.get('merge_pending'):raise RuntimeError('Snapshot already merged; use the original Run')
        usage=original.get('usage',{})
        overrides={'LOCAL_ONLY':'true','MAX_LLM_CALLS_PER_RUN':str(max(0,s.integer('MAX_LLM_CALLS_PER_RUN',500)-usage.get('calls',0))),
            'MAX_TOTAL_TOKENS_PER_RUN':str(max(0,s.integer('MAX_TOTAL_TOKENS_PER_RUN',2000000)-usage.get('input_tokens',0)-usage.get('output_tokens',0))),
            'MAX_API_COST_USD_PER_RUN':str(max(0,s.number('MAX_API_COST_USD_PER_RUN',10)-usage.get('estimated_cost_usd',0)))}
        engine=Engine(Settings(overrides=overrides),run_id=info['snapshot_run'],resume=True)
        if args.retry_api_quota:engine.provider.controller.retry_quota_once('openai')
        engine.state['limitations']=[x for x in engine.state['limitations'] if not x.startswith('Additional paid analysis awaits user approval')]
        engine.state['status']='ANALYZING'
        engine.state['analysis_source_snapshot']={'created_at':now(),'source_versions':{d.source_id:d.content_hash for d in engine.store.documents()},
            'scope':'Partial company analysis of this immutable saved corpus; live collection may contain newer or additional sources'}
        result=engine.run('analyze')
        print(json.dumps({'snapshot_run':engine.store.run_id,'status':result['status'],'phase':result['phase'],'tasks':len(result['tasks']),'usage':result['usage']}))
        if result['status'] in ('BLOCKED','FAILED'):raise SystemExit(2)
        return
    if args.merge:
        info=json.loads(manifest.read_text(encoding='utf-8'))
        if not info.get('merge_pending'):
            print(json.dumps({'already_merged':True,'snapshot_run':info['snapshot_run']}));return
        snapshot=Store(s,info['snapshot_run']);snap=snapshot.load_run()
        lock=RunLock(s.path('DATA_DIR','./data')/'locks'/(parent.run_id+'.lock')).acquire()
        try:
            state=parent.load_run();current={d.source_id:d for d in parent.documents()};old={d.source_id:d for d in snapshot.documents()};merged=0
            for key,analysis in snap['analyses'].items():
                sid=analysis['source_id']
                if sid not in current or current[sid].content_hash!=old[sid].content_hash:continue
                previous=state['analyses'].get(key)
                if previous==analysis:continue
                if previous:state.setdefault('analysis_history',{}).setdefault(key,[]).append(previous)
                state['analyses'][key]=analysis;merged+=1
            state['analysis_splits']=sorted(set(state.get('analysis_splits',[]))|set(snap.get('analysis_splits',[])))
            state.setdefault('analysis_failures',{}).update(snap.get('analysis_failures',{}))
            if snap.get('analysis_source_snapshot'):
                versions=snap['analysis_source_snapshot']['source_versions']
                unchanged={sid for sid,h in versions.items() if sid in current and current[sid].content_hash==h}
                def citations(task):
                    from knowledge_engine.schemas import TASK_FIELDS
                    return [c for f in TASK_FIELDS for fact in (task[f] if isinstance(task[f],list) else [task[f]]) for c in fact['evidence']]+task.get('classification_evidence',[])
                eligible={sid for sid in unchanged if current[sid].metadata.get('public') and not current[sid].analysis_status.startswith('EXCLUDED')}
                valid=[task for task in snap['tasks'] if all(c['source_id'] in eligible for c in citations(task))]
                for task in state['tasks']:
                    state.setdefault('task_history',[]).append({'task':task,'reason':'Superseded by saved-corpus analysis snapshot'})
                state['tasks']=valid;ids={t['task_id'] for t in valid}
                for item in snap.get('task_history',[]):
                    if item not in state.setdefault('task_history',[]):state['task_history'].append(copy.deepcopy(item))
                state['reviews']={k:v for k,v in snap['reviews'].items() if k in ids}
                from knowledge_engine.analysis import validate_tasks
                state['evidence_validation']=validate_tasks(valid,list(current.values()))
                for field in ('task_groups','task_signal_exclusions','unassigned_task_signals','task_inventory_review','review_fingerprints',
                    'task_definition_failures','semantic_llm_attempts','document_tool_calls','task_clustering_batches',
                    'task_group_candidates','analysis_prompt_versions','reference_resolution_corpus','tool_results',
                    'task_candidate_reviews','organization_analysis_inputs','task_clustering_inputs'):
                    if field in snap:state[field]=copy.deepcopy(snap[field])
                state['organization']=snap['organization'];state['analysis_source_snapshot']=snap['analysis_source_snapshot']
                # The frozen corpus established these inputs before synthesis.
                # Keep their fingerprints so later new documents do not force
                # every old organization/clustering batch through the model again.
                from knowledge_engine.analysis import analysis_chunks
                from knowledge_engine.storage import digest
                active={c['chunk_id'] for d in old.values() if d.access_status=='FETCHED' and d.metadata.get('public') and not d.analysis_status.startswith('EXCLUDED') for c in analysis_chunks(d,s,snap)}
                canonical=[a for k,a in snap['analyses'].items() if k in active and not a.get('reused_from')]
                if snap.get('organization'):
                    state['organization_analysis_inputs']={a['chunk']:digest(json.dumps({'source_id':a['source_id'],
                        'departments':a['result']['department_candidates'],'roles':a['result']['role_candidates'],
                        'summary':a['result']['summary']},ensure_ascii=False,sort_keys=True)) for a in canonical}
                if snap.get('task_groups'):
                    state['task_clustering_inputs']={a['chunk']+':'+str(j):digest(json.dumps([signal,
                        {'source_id':a['source_id'],'document_category':a['result']['document_category'],'title':old[a['source_id']].title}],
                        ensure_ascii=False,sort_keys=True)) for a in canonical for j,signal in enumerate(a['result']['task_signals'])}
                state['analysis_source_snapshot']['merged_at']=now();state['analysis_source_snapshot']['changed_or_missing_sources']=sorted(set(versions)-unchanged)
                state['references']=snap['references'];state['semantic_done']=snap.get('semantic_done',[])
                state.setdefault('limitations',[]).append('Company analysis is limited to saved source snapshot '+snapshot.run_id+'; additional collected sources may remain unanalyzed')
                for sid in unchanged:
                    if not current[sid].analysis_status.startswith('EXCLUDED'):
                        current[sid].analysis_status=old[sid].analysis_status;parent.put(current[sid])
                    if sid in snap.get('analysis_accounting',{}):state.setdefault('analysis_accounting',{})[sid]=snap['analysis_accounting'][sid]
                state['phase']=snap['phase'];state['snapshot_analysis_status']=snap['status']
                if snap['status']=='BLOCKED':state['limitations'].extend(x for x in snap['limitations'] if x not in state['limitations'])
            # Preserve original timestamps and attempt IDs; merging twice is safe.
            existing={(a,k,v) for a,k,v in parent.db.execute('SELECT at,kind,value FROM events WHERE run=?',(parent.run_id,))}
            kinds={'api_attempt','api_usage','api_error','structured_error','analysis_chunk_deferred','network_response',
                'semantic_tool','semantic_stop','semantic_deferred','semantic_analysis_reused','semantic_resolved_locally',
                'task_patch','validation_stop','task_definition_deferred','document_analysis_budget_deferred',
                'budget_authorization','analysis_restart_for_budget_fix','clustering_cache_recovered','retrieval_policy','quota_recheck_authorized','task_candidate_review'}
            event_count=0
            for a,k,v in snapshot.db.execute('SELECT at,kind,value FROM events WHERE run=? ORDER BY rowid',(snapshot.run_id,)):
                if k not in kinds or (a,k,v) in existing:continue
                parent.db.execute('INSERT INTO events VALUES (?,?,?,?)',(parent.run_id,a,k,v));event_count+=1
            parent.db.commit()
            if snapshot.run_id not in state.setdefault('merged_cache_hit_snapshots',{}):
                hits=snap.get('usage',{}).get('cache_hits',0)
                state.setdefault('usage',{})['cache_hits']=state.get('usage',{}).get('cache_hits',0)+hits
                state['merged_cache_hit_snapshots'][snapshot.run_id]=hits
            UsageTracker(s,parent,state)
            for key,values in snap.get('analysis_history',{}).items():
                for value in values:
                    if value not in state.setdefault('analysis_history',{}).setdefault(key,[]):state['analysis_history'][key].append(value)
            state['status']='PARTIAL';state['phase']=snap['phase'] if snap.get('analysis_source_snapshot') else 'DOCUMENT_ANALYSIS';state['updated_at']=now()
            if snap.get('budget_block'):
                state['budget_block']={'reason':snap['budget_block']['reason'],'approved_limits':{key:s.number(key) for key in
                    ('MAX_TOTAL_TOKENS_PER_RUN','MAX_API_COST_USD_PER_RUN','MAX_LLM_CALLS_PER_RUN')}}
            parent.event('extraction_snapshot_merged',{'snapshot_run':snapshot.run_id,'analyses':merged,'events':event_count})
            parent.save_run(state);export_run(s,parent,state)
            info.update(merged_at=now(),merge_pending=False,merged_analyses=merged);atomic_json(manifest,info)
            print(json.dumps({'analyses_merged':merged,'events_merged':event_count,'usage':state['usage']}))
        finally:lock.release()
        return
    if manifest.exists() and json.loads(manifest.read_text(encoding='utf-8')).get('merge_pending'):
        raise RuntimeError('An extraction snapshot is still pending merge; preserve it before starting another worker')
    rid='extract_'+now().replace(':','').replace('-','').split('.')[0]
    state=copy.deepcopy(original);state.update(run_id=rid,parent_run=parent.run_id,created_at=now(),status='INITIALIZED',
        phase='INITIALIZED',queue=[],tasks=[],reviews={},organization=None,references=[],analysis_accounting={})
    state.pop('usage',None);state.pop('paused_at',None);state.pop('pause_checkpoint',None)
    snapshot=Store(s,rid)
    for doc in parent.documents():
        if doc.access_status=='FETCHED':snapshot.put(doc)
    snapshot.save_run(state)
    usage=original.get('usage',{})
    overrides={'LOCAL_ONLY':'true','MAX_LLM_CALLS_PER_RUN':str(max(0,s.integer('MAX_LLM_CALLS_PER_RUN',500)-usage.get('calls',0))),
        'MAX_TOTAL_TOKENS_PER_RUN':str(max(0,s.integer('MAX_TOTAL_TOKENS_PER_RUN',2000000)-usage.get('input_tokens',0)-usage.get('output_tokens',0))),
        'MAX_API_COST_USD_PER_RUN':str(max(0,s.number('MAX_API_COST_USD_PER_RUN',10)-usage.get('estimated_cost_usd',0)))}
    engine=Engine(Settings(overrides=overrides),run_id=rid,resume=True)
    atomic_json(manifest,{'snapshot_run':rid,'parent_run':parent.run_id,'source_count':len(snapshot.documents()),'merge_pending':True})
    try:
        if not engine.provider:raise RuntimeError('Authorized provider is unavailable')
        pipeline=AnalysisPipeline(engine.s,engine.store,engine.state,engine.provider,engine.discovery)
        pipeline.run(extract_only=True)
        # One bounded second pass handles newly split overflowing chunks.
        pipeline.run(extract_only=True)
        engine.state['phase']='DOCUMENT_ANALYSIS_EXTRACTED';engine.state['status']='PARTIAL'
    except Exception as exc:
        engine.state['status']='PARTIAL';engine.state['limitations'].append(engine.s.redact(type(exc).__name__+': '+str(exc)))
        engine.store.event('snapshot_error',{'type':type(exc).__name__,'detail':engine.s.redact(str(exc))})
    finally:
        engine.discovery.checkpoint();export_run(engine.s,engine.store,engine.state);engine.close()
    print(json.dumps({'snapshot_run':rid,'analysis_entries':len(engine.state['analyses']),'usage':engine.state.get('usage')}))

if __name__=='__main__':main()
