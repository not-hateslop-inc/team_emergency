"""Local consistent database/code backup; does not change Run status or budgets."""
import json,shutil,sqlite3,sys
from datetime import datetime,timezone
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from config import ROOT,Settings
from knowledge_engine.storage import Store,atomic_json,now
from knowledge_engine.run_lock import RunLock


def main():
    s=Settings();rid='20261127T023017_c616a71e'
    lock=RunLock(s.path('DATA_DIR','./data')/'locks'/(rid+'.lock')).acquire()
    try:
        store=Store(s,rid);state=store.load_run()
        stamp=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
        backup=s.path('DATA_DIR','./data')/'backups'/('checkpoint_'+stamp)
        backup.mkdir(parents=True,exist_ok=False)
        destination=sqlite3.connect(backup/'knowledge.db')
        try:
            store.db.backup(destination)
            integrity=destination.execute('PRAGMA quick_check').fetchone()[0]
            if integrity!='ok':raise RuntimeError('Backup database integrity check failed')
        finally:destination.close()
        for name in ('config.py','main.py','api_registry.py','api_healthcheck.py','README.md','ACCESS_VALIDATION.md',
                     'IMPROVEMENT_VALIDATION.md','.gitignore','.env','.env.example','requirements.txt','requirements.lock.txt','pytest.ini'):
            if (ROOT/name).exists():shutil.copy2(ROOT/name,backup/name)
        for name in ('knowledge_engine','frontend','tests','tools','config'):
            shutil.copytree(ROOT/name,backup/name,ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
        report={'at':now(),'backup_path':str(backup),'run_id':rid,'status':state['status'],'phase':state['phase'],
            'sources':len(store.documents()),'tasks':len(state['tasks']),'queue':len(state['queue']),
            'usage':state['usage'],'database_quick_check':integrity,'paid_calls':0,
            'note':'Local private backup under ignored data/. Raw media/browser files remain preserved at their original paths; this is a database/code checkpoint, not a standalone archive of every media file.'}
        atomic_json(backup/'manifest.json',report)
        atomic_json(s.path('OUTPUT_DIR','./outputs')/'latest_checkpoint_backup.json',report)
        print(json.dumps({'backup_path':str(backup),'database_quick_check':integrity,'paid_calls':0}))
    finally:lock.release()


if __name__=='__main__':main()
