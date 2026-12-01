"""Save a user-requested pause after the worker processes have been stopped."""
from collections import Counter
from datetime import datetime,timezone
import hashlib
import json
from pathlib import Path
import shutil
import sqlite3
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from config import ROOT,Settings
from knowledge_engine.storage import Store,atomic_json,now
from knowledge_engine.run_lock import RunLock
from knowledge_engine.providers import UsageTracker
from knowledge_engine.requests_control import RequestController
from knowledge_engine.analysis import analysis_chunks
from knowledge_engine.export import export_run

def main():
    s=Settings();stamp=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    baseline=json.loads((ROOT/'outputs/baseline_audit.json').read_text(encoding='utf-8'))
    report={'paused_at':now(),'reason':'User requested to save and continue later','workers_stopped':True,
        'staging_merge_pending':True,'runs':{},'credential_settings_unchanged':{},'original_tests_unchanged':{}}
    for key,expected in baseline['credential_fingerprints'].items():
        report['credential_settings_unchanged'][key]=hashlib.sha256(str(s.get(key)).encode()).hexdigest()==expected
    for rid in ['20261127T023017_c616a71e','frontier_stage_20261127T034955']:
        store=Store(s,rid);lock=RunLock(s.path('DATA_DIR','./data')/'locks'/(rid+'.lock')).acquire()
        try:
            state=store.load_run();state['resume_phase']=state.get('phase');state['phase']='PAUSED_BY_USER'
            state['status']='PARTIAL';state['paused_at']=report['paused_at'];state['pause_reason']=report['reason']
            UsageTracker(s,store,state) # Local ledger reconciliation only; never calls an API.
            docs=store.documents()
            eligible=[c for d in docs if d.access_status=='FETCHED' and d.metadata.get('public') and not d.analysis_status.startswith('EXCLUDED') for c in analysis_chunks(d,s,state)]
            value={'stored_sources':len(docs),'fetched_sources':sum(d.access_status=='FETCHED' for d in docs),
                'fetched_by_platform':dict(Counter(d.platform for d in docs if d.access_status=='FETCHED')),
                'queue':len(state['queue']),'analysis_entries_including_history':len(state['analyses']),
                'eligible_current_chunks':len(eligible),'current_chunks_analyzed':sum(c['chunk_id'] in state['analyses'] for c in eligible),
                'tasks':len(state['tasks']),'resume_phase':state['resume_phase'],'usage':state.get('usage',{}),
                'structured_output_failures':len(store.events('structured_error'))}
            state['pause_checkpoint']=value;store.event('user_requested_pause',value);store.save_run(state)
            export_run(s,store,state);report['runs'][rid]=value
        finally:lock.release()
    control=Store(s,'pause_maintenance');controller=RequestController(s,control)
    for service in controller.snapshot():
        if service.get('active_requests') or service.get('active_navigations'):
            control.event('stopped_worker_counters',{'service':service['service'],'previous_active_requests':service.get('active_requests'),
                'previous_active_navigations':service.get('active_navigations'),'reason':'All task workers stopped; includes legacy stale counters. Reservations are not refunded.'})
            service['active_requests']=0;service['active_navigations']=0;service['counter_reconciled_at']=report['paused_at'];controller.save(service)
    report['service_states']=controller.snapshot()
    backup=ROOT/'data/backups'/('paused_'+stamp);backup.mkdir(parents=True)
    target=sqlite3.connect(backup/'knowledge.db');control.db.backup(target);target.close()
    for name in ['config.py','main.py','api_registry.py','api_healthcheck.py','README.md','ACCESS_VALIDATION.md',
                 '.gitignore','.env','.env.example','requirements.txt','requirements.lock.txt','pytest.ini']:
        if (ROOT/name).exists():shutil.copy2(ROOT/name,backup/name)
    for name in ['knowledge_engine','frontend','tests','tools','config']:
        shutil.copytree(ROOT/name,backup/name,ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
    old=ROOT/'data/backups/20261127T030459Z'
    for original in (old/'tests').glob('*.py'):
        current=ROOT/'tests'/original.name
        report['original_tests_unchanged'][original.name]=current.exists() and original.read_bytes()==current.read_bytes()
    baseline_db=sqlite3.connect(old/'knowledge.db');store=Store(s,'20261127T023017_c616a71e')
    current={d.source_id:d for d in store.documents()};preserved=0;total=0
    for sid,value in baseline_db.execute('SELECT id,value FROM sources WHERE run=?',(store.run_id,)):
        d=json.loads(value)
        if d['access_status']!='FETCHED':continue
        total+=1;raw=d['raw_content']
        history=[json.loads(v)['raw_content'] for v, in store.db.execute('SELECT value FROM source_versions WHERE run=? AND id=?',(store.run_id,sid))]
        if (sid in current and current[sid].raw_content==raw) or raw in history:preserved+=1
    report['legacy_fetched_raw_preservation']={'total':total,'preserved_in_current_or_versions':preserved}
    report['backup']=str(backup.relative_to(ROOT));report['junit']='outputs/test_results_improved.xml'
    report['important']='Original and staging Runs are saved separately, not merged. No final whole-company task analysis is complete.'
    atomic_json(ROOT/'outputs/pause_checkpoint.json',report)
    manifest=json.loads((ROOT/'outputs/frontier_stage.json').read_text(encoding='utf-8'))
    manifest.update(fetched=report['runs']['frontier_stage_20261127T034955']['fetched_sources'],
        queue=report['runs']['frontier_stage_20261127T034955']['queue'],paused_at=report['paused_at'],merge_pending=True)
    atomic_json(ROOT/'outputs/frontier_stage.json',manifest)
    for rid in report['runs']:
        out=ROOT/'outputs'/rid
        for name in ['request_diagnostics.json','connector_status.json']:
            # Re-export the preserved pause state with reconciled local worker counters.
            store=Store(s,rid);export_run(s,store,store.load_run());break
    print(json.dumps({'backup':report['backup'],'runs':report['runs'],'settings_preserved':report['credential_settings_unchanged'],
        'original_tests_unchanged':report['original_tests_unchanged'],'raw_preservation':report['legacy_fetched_raw_preservation']},ensure_ascii=True))

if __name__=='__main__':main()
