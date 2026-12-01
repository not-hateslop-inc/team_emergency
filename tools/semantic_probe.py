"""Live smoke test using only public text previously collected from the root graph."""
import json
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from config import Settings
from knowledge_engine.service import Engine
from knowledge_engine.storage import Store, now
from knowledge_engine.export import export_run


def main():
    sys.stdout.reconfigure(encoding='utf-8',errors='replace')
    s=Settings(overrides={'MAX_AI_TOOL_CALLS_PER_DOCUMENT':'4'})
    source=Store(s)
    rid=source.db.execute("SELECT run FROM sources GROUP BY run ORDER BY COUNT(*) DESC LIMIT 1").fetchone()[0]
    if not rid:raise RuntimeError('Run discover first')
    source.run_id=rid
    original=source.load_run()
    engine=Engine(s,root=original['root_url'])
    engine.state['limitations'].append('Semantic probe analyzes the education department text only; not a full-company analysis')
    engine.state['queue']=[]
    engine.scope.grants=original['grants']
    engine.state['edges']=original['edges']
    for d in source.documents():
        engine.store.put(d);engine.state['visited'].append(d.source_id)
    candidates=[d for d in source.documents() if d.access_status=='FETCHED' and d.metadata.get('public') and d.platform=='notion' and d.parent_id]
    if not candidates:raise RuntimeError('No fetched public department document')
    try:
        for doc in candidates[:1]:engine.discovery.semantic(doc)
        engine.state['status']='PARTIAL'
    except Exception as exc:
        engine.state['status']='BLOCKED';engine.state['limitations'].append(s.redact(str(exc)))
    finally:
        engine.discovery.checkpoint();export_run(s,engine.store,engine.state);engine.router.close()
    print(json.dumps({'run_id':engine.store.run_id,'status':engine.state['status'],'usage':engine.state.get('usage'),
        'references':engine.state['references'],'tools':engine.store.events('semantic_tool'),
        'limitations':engine.state['limitations']},ensure_ascii=False,indent=2))


if __name__=='__main__':main()
