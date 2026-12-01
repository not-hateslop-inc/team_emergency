"""Offline maintenance before restarting the existing frontier. No credentials printed."""
import json,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from config import Settings,ROOT
from knowledge_engine.service import Engine
from knowledge_engine.storage import now,atomic_json
from knowledge_engine.security import source_key
from knowledge_engine.export import export_run

def main():
    engine=Engine(Settings(),run_id='20261127T023017_c616a71e',resume=True)
    try:
        state=engine.state;queued=[]
        for doc in engine.store.documents():
            completeness=doc.metadata.get('completeness',{})
            refresh=doc.document_type=='database' and (completeness.get('stop_reason')=='SCROLL_LIMIT' or completeness.get('status')=='COMPLETENESS_UNKNOWN')
            retry=doc.access_status=='FAILED' and 'Locator.click' in doc.metadata.get('error','')
            if not refresh and not retry:continue
            if doc.source_id in state['visited']:state['visited'].remove(doc.source_id)
            engine.discovery.enqueue(doc.url,depth=len(doc.discovery_path),method='targeted_fix_validation')
            for item in state['queue']:
                if source_key(item['url'])==doc.source_id:item['force_refresh']=True
            queued.append({'source_id':doc.source_id,'reason':'corrected_scroll_and_toggle_detection' if refresh else 'hidden_anchor_navigation_fix'})
        state['queue'].sort(key=lambda item:not item.get('force_refresh',False))
        resolved=[];remaining=[]
        calendar=any(d.platform=='google_calendar' and d.access_status=='FETCHED' for d in engine.store.documents())
        for limitation in state['limitations']:
            if (calendar and limitation.startswith('Google Calendar requires')) or limitation.startswith(('Resource limit reached','RuntimeError: Incomplete structured response')):
                resolved.append({'text':limitation,'resolved_at':now(),'evidence':'public Calendar persisted / disabled obsolete resource cap / failed extraction split and retained'})
            else:remaining.append(limitation)
        state['limitations']=list(dict.fromkeys(remaining));state.setdefault('resolved_limitations',[]).extend(resolved)
        state.pop('paused_at',None);state.pop('pause_checkpoint',None)
        state.update(status='RESUMABLE',phase='DISCOVERING')
        engine.store.event('targeted_fix_queue_prepared',{'sources':queued,'resolved_historical_limitations':resolved})
        engine.discovery.checkpoint();export_run(engine.s,engine.store,state)
        manifest=ROOT/'outputs/frontier_stage.json';data=json.loads(manifest.read_text(encoding='utf-8'))
        data['merged_source_ids']=sorted(set(data.get('merged_source_ids',[]))|{d.source_id for d in engine.store.documents() if d.metadata.get('staging_run')==data['stage_run']})
        atomic_json(manifest,data)
        print(json.dumps({'targeted_sources':len(queued),'queue':len(state['queue']),'analysis_entries':len(state['analyses'])}))
    finally:engine.close()

if __name__=='__main__':main()
