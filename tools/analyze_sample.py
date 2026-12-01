"""Live AI smoke test on one collected public department, explicitly marked partial."""
from pathlib import Path
import argparse
import json
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from config import Settings
from knowledge_engine.storage import Store
from knowledge_engine.service import Engine
from knowledge_engine.analysis import AnalysisPipeline
from knowledge_engine.export import export_run


def main():
    sys.stdout.reconfigure(encoding='utf-8',errors='replace')
    parser=argparse.ArgumentParser();parser.add_argument('--run-id',required=True);parser.add_argument('--source-id',required=True)
    args=parser.parse_args();s=Settings()
    source=Store(s,args.run_id);original=source.load_run()
    doc=next(d for d in source.documents() if d.source_id==args.source_id)
    if not doc.metadata.get('public'):raise ValueError('Only collected public sources are authorized')
    engine=Engine(s,root=original['root_url'])
    engine.state['queue']=[];engine.state['visited']=[doc.source_id]
    engine.state['limitations']=['Single-source live analysis smoke test. Does not represent the full company corpus.']
    engine.store.put(doc)
    try:
        AnalysisPipeline(s,engine.store,engine.state,engine.provider,engine.discovery).run()
        engine.state['status']='PARTIAL'
    except Exception as exc:
        engine.state['status']='BLOCKED';engine.state['limitations'].append(s.redact(type(exc).__name__+': '+str(exc)))
    finally:
        engine.discovery.checkpoint();export_run(s,engine.store,engine.state);engine.router.close()
    print(json.dumps({'run_id':engine.store.run_id,'status':engine.state['status'],'usage':engine.state.get('usage'),
        'tasks':[{'name':t['task_name']['value'],'department':t['department_name']} for t in engine.state['tasks']],
        'limitations':engine.state['limitations']},ensure_ascii=False,indent=2))


if __name__=='__main__':main()
