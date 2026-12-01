"""Collect a snapshot of the existing frontier without writing an active Run.

The staging Run shares the service controller and caches. Merge is a separate,
locked operation after analysis has stopped, preserving both histories.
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
from knowledge_engine.security import ScopePolicy,source_key
from knowledge_engine.connectors import ConnectorRouter
from knowledge_engine.discovery import DiscoveryController
from knowledge_engine.export import export_run
from knowledge_engine.requests_control import service_for

def main():
    sys.stdout.reconfigure(encoding='utf-8',errors='replace')
    parser=argparse.ArgumentParser();parser.add_argument('--max-pages',type=int,default=25)
    parser.add_argument('--merge',action='store_true');args=parser.parse_args()
    s=Settings(overrides={'DISCOVERY_MAX_ATTEMPTS':str(args.max_pages),'RUN_SERVICES':'notion_public'})
    original=Store(s,'20261127T023017_c616a71e')
    if args.merge:
        manifest=json.loads(Path('outputs/frontier_stage.json').read_text(encoding='utf-8'))
        stage=Store(s,manifest['stage_run']);stage_state=stage.load_run()
        lock=RunLock(s.path('DATA_DIR','./data')/'locks'/(original.run_id+'.lock')).acquire()
        try:
            state=original.load_run();scope=ScopePolicy(state['root_url'],state.get('grants'));discovery=DiscoveryController(s,original,state,scope,None)
            prior={d.source_id:d for d in original.documents()};merged=[]
            for doc in stage.documents():
                if doc.access_status!='FETCHED':continue
                if doc.source_id in prior and prior[doc.source_id].access_status=='FETCHED' and not (doc.metadata.get('raw_artifact') and not prior[doc.source_id].metadata.get('raw_artifact')):continue
                doc.metadata['staging_run']=stage.run_id;original.put(doc);merged.append(doc.source_id)
                if doc.source_id not in state['visited']:state['visited'].append(doc.source_id)
            state['queue']=[i for i in state['queue'] if source_key(i['url']) not in merged]
            # Preserve each observed parent/View; grant only links actually in stage evidence.
            for e in stage_state.get('edges',[]):
                if e not in state['edges']:state['edges'].append(e)
            for key,grant in stage_state.get('grants',{}).items():
                entry=scope.grants.setdefault(key,copy.deepcopy(grant))
                for observation in grant.get('observations',[]):
                    if observation not in entry.setdefault('observations',[]):entry['observations'].append(observation)
                for view in grant.get('view_ids',[]):
                    if view not in entry.setdefault('view_ids',[]):entry['view_ids'].append(view)
            for item in stage_state['queue']:
                if source_key(item['url']) not in state['visited']:
                    discovery.enqueue(item['url'],item.get('parent'),item.get('depth',0),item.get('method','explicit_link'))
            state['status']='PARTIAL';discovery.checkpoint();export_run(s,original,state)
            original.event('frontier_stage_merged',{'stage_run':stage.run_id,'source_ids':merged})
            manifest['merge_pending']=False;manifest['merged_at']=now()
            manifest['merged_source_ids']=sorted(set(manifest.get('merged_source_ids',[]))|set(merged)|{
                d.source_id for d in original.documents() if d.metadata.get('staging_run')==stage.run_id})
            atomic_json('outputs/frontier_stage.json',manifest)
            print(json.dumps({'merged':len(merged),'sources':len(original.documents()),'queue':len(state['queue'])}))
        finally:lock.release()
        return
    snapshot=original.load_run();fetched={d.source_id for d in original.documents() if d.access_status=='FETCHED'}
    rid='frontier_stage_'+now().replace(':','').replace('-','').split('.')[0]
    stage=Store(s,rid);state=copy.deepcopy(snapshot);state.update(run_id=rid,parent_run=original.run_id,
        phase='DISCOVERING',status='PARTIAL',analyses={},tasks=[],reviews={},organization=None,references=[],usage={})
    state.pop('usage',None)
    state['queue']=[i for i in state['queue'] if source_key(i['url']) not in fetched and service_for(i['url'])=='notion_public']
    lock=RunLock(s.path('DATA_DIR','./data')/'locks'/(rid+'.lock')).acquire()
    scope=ScopePolicy(state['root_url'],state.get('grants'));router=ConnectorRouter(s,scope,stage,headed=True)
    discovery=DiscoveryController(s,stage,state,scope,router)
    try:
        discovery.checkpoint();discovery.drain()
    finally:
        router.close();discovery.checkpoint();export_run(s,stage,state);lock.release()
        atomic_json('outputs/frontier_stage.json',{'stage_run':rid,'original_run':original.run_id,
            'fetched':sum(d.access_status=='FETCHED' for d in stage.documents()),'queue':len(state['queue']),
            'merge_command':'.\\.venv\\Scripts\\python.exe tools/collect_frontier_stage.py --merge'})
    print(json.dumps({'stage_run':rid,'fetched':sum(d.access_status=='FETCHED' for d in stage.documents())}))

if __name__=='__main__':main()
