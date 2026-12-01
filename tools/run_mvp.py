"""Bounded collection followed automatically by task definition/reorganization."""
import argparse,json,os,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from config import Settings
from knowledge_engine.storage import atomic_json,now
from knowledge_engine.storage import Store
from knowledge_engine.service import Engine
from knowledge_engine.mvp_jobs import job_path


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--run-id');args=parser.parse_args()
    settings=Settings();settings.values['DISCOVERY_MAX_ATTEMPTS']=str(settings.integer('MVP_COLLECTION_MAX_PAGES',8))
    engine=None
    try:
        before={d.source_id:d.content_hash for d in Store(settings,args.run_id).documents()} if args.run_id else {}
        engine=Engine(settings,run_id=args.run_id,resume=bool(args.run_id))
        state=engine.run('discover')
        changed=[d.source_id for d in Store(settings,state['run_id']).documents()
            if d.access_status=='FETCHED' and before.get(d.source_id)!=d.content_hash]
        analysis_settings=Settings(overrides={'LOCAL_ONLY':'true','INCREMENTAL_SOURCE_IDS':changed})
        engine=Engine(analysis_settings,run_id=state['run_id'],resume=True)
        state=engine.run('analyze')
        atomic_json(job_path(settings),{'status':'DONE' if state['status']!='BLOCKED' else 'PAUSED',
            'finished_at':now(),'run_id':state['run_id'],'tasks':len(state['tasks']),
            'needs_review':state['status']!='COMPLETED','pid':os.getpid()})
    except Exception as exc:
        if engine:engine.close()
        atomic_json(job_path(settings),{'status':'FAILED','finished_at':now(),'run_id':args.run_id,'pid':os.getpid()})
        print(settings.redact(str(exc)),file=sys.stderr);raise


if __name__=='__main__':main()
