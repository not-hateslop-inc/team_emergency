import argparse
import json
import sys
from config import Settings


def main():
    if hasattr(sys.stdout,'reconfigure'):sys.stdout.reconfigure(encoding='utf-8',errors='replace')
    p=argparse.ArgumentParser(description='Read-only organizational intelligence engine')
    p.add_argument('command',choices=['doctor','discover','analyze','redefine','run','resume','validate','recover','reuse-analysis','probe','mcp-auth','mcp-probe'])
    p.add_argument('--root-url');p.add_argument('--run-id');p.add_argument('--headed',action='store_true')
    p.add_argument('--retry-failed',action='store_true');p.add_argument('--live',action='store_true')
    p.add_argument('--refresh-databases',action='store_true',help='Refresh observed public Notion database views and discover rendered record IDs')
    p.add_argument('--max-resources',type=int)
    p.add_argument('--max-pages',type=int)
    p.add_argument('--platform')
    p.add_argument('--local-only',action='store_true')
    p.add_argument('--task-ids',nargs='+',help='Existing task IDs to revise or merge with redefine')
    p.add_argument('--instruction-file',help='UTF-8 local editing request for redefine')
    p.add_argument('--synthesis-only',action='store_true',help='Use saved candidate groups and current-valid cached evidence for paid task definitions/review; skip collection, document extraction and reclustering')
    p.add_argument('--retry-api-quota',action='store_true',help='Explicitly permit one OpenAI request after resolving a saved billing quota')
    args=p.parse_args()
    overrides={}
    if args.max_resources is not None:overrides['MAX_DISCOVERY_RESOURCES']=str(args.max_resources)
    if args.max_pages is not None:overrides['DISCOVERY_MAX_ATTEMPTS']=str(args.max_pages)
    if args.platform:overrides['RUN_SERVICES']=args.platform
    if args.local_only:overrides['LOCAL_ONLY']='true'
    if args.synthesis_only:
        if args.command!='analyze':p.error('--synthesis-only requires analyze')
        overrides.update(LOCAL_ONLY='true',SYNTHESIS_ONLY='true')
    if args.command=='redefine':
        if not args.task_ids or not args.instruction_file:p.error('redefine requires --task-ids and --instruction-file')
        from pathlib import Path
        instruction=Path(args.instruction_file).read_text(encoding='utf-8')
        if not instruction.strip() or len(instruction)>6000:p.error('Editing request must contain 1–6000 characters')
        overrides.update(LOCAL_ONLY='true',TASK_REVISION_IDS=args.task_ids,TASK_REVISION_INSTRUCTION=instruction)
    s=Settings(overrides=overrides)
    if args.command=='doctor':
        from api_healthcheck import doctor
        print(json.dumps(doctor(s,live=args.live),ensure_ascii=False,indent=2));return
    if args.command in ('mcp-auth','mcp-probe'):
        from knowledge_engine.storage import Store,atomic_json
        from knowledge_engine.security import ScopePolicy,SafeHTTP,FetchError
        from knowledge_engine.requests_control import RequestController
        store=Store(s,args.run_id or 'notion_mcp_connection')
        scope=ScopePolicy(args.root_url or s.get('ROOT_URL'))
        if args.command=='mcp-auth':
            from knowledge_engine.mcp_connector import NotionMCPConnector
            result=NotionMCPConnector(s,scope,store).authenticate()
            s.values['NOTION_MCP_ENABLED']='true'
            path=s.path('SYSTEM_CONFIG_PATH','./config/system.json')
            config=json.loads(path.read_text(encoding='utf-8'));config['NOTION_MCP_ENABLED']='true';atomic_json(path,config)
        else:
            result={'service':'notion_mcp','authenticated':False}
            try:
                from mcp.types import LATEST_PROTOCOL_VERSION
                response=SafeHTTP(s,RequestController(s,store)).request('POST','https://mcp.notion.com/mcp',cache=False,read_api=True,
                    headers={'Accept':'application/json, text/event-stream'},json={'jsonrpc':'2.0','id':1,'method':'initialize',
                        'params':{'protocolVersion':LATEST_PROTOCOL_VERSION,'capabilities':{},'clientInfo':{'name':'org-intelligence-readonly','version':'0.1'}}})
                result['http_status']=response.status_code
                result['status']='ENDPOINT_REACHABLE_NOT_AUTHENTICATED'
            except FetchError as exc:result.update(status='WAITING_FOR_AUTH' if exc.status=='INVALID_CREDENTIALS' else exc.status,detail=str(exc))
            result.update(method='POST',rpc_method='initialize',authenticated_company_access_verified=False)
        atomic_json(s.path('OUTPUT_DIR','./outputs')/'mcp_probe.json',result)
        print(json.dumps(result,ensure_ascii=False));return
    from knowledge_engine.service import Engine
    resume=args.command in ('resume','analyze','redefine','validate','recover','reuse-analysis','probe') or bool(args.run_id)
    engine=Engine(s,args.root_url,args.run_id,resume=resume,headed=True if args.headed else None)
    if args.retry_api_quota:
        if not engine.provider:raise ValueError('Configured provider required')
        engine.provider.controller.retry_quota_once('openai')
    if args.command=='recover':
        from knowledge_engine.recovery import recover_run
        from knowledge_engine.export import export_run
        value=recover_run(engine);export_run(s,engine.store,engine.state)
        print(json.dumps({'new_record_links':value['recovered_record_links'],'unique_observed_records':value['observed_unique_record_ids'],'queue':len(engine.state['queue'])}));engine.close();return
    if args.command=='reuse-analysis':
        from knowledge_engine.analysis_reuse import reuse_identical_analyses
        from knowledge_engine.export import export_run
        try:
            value=reuse_identical_analyses(s,engine.store,engine.state)
            engine.discovery.checkpoint();export_run(s,engine.store,engine.state)
            print(json.dumps({'reused_chunks':value['reused_chunks'],'reused_sources':len(value['sources']),
                'collection_metadata_updates':value['collection_metadata_updates'],'paid_calls':0}))
        finally:engine.close()
        return
    if args.command=='probe':
        from knowledge_engine.requests_control import service_for
        eligible=next((i for i in engine.state['queue'] if not args.platform or service_for(i['url'])==args.platform),None)
        if not eligible:raise ValueError('No pending observed source matches the requested platform')
        engine.state['queue'].remove(eligible);engine.state['queue'].insert(0,eligible)
        s.values['DISCOVERY_MAX_ATTEMPTS']='1';engine.discovery.checkpoint()
        args.command='discover'
    if args.refresh_databases:
        for doc in engine.store.documents():
            if doc.platform=='notion' and doc.document_type=='database':
                if doc.source_id in engine.state['visited']:engine.state['visited'].remove(doc.source_id)
                engine.discovery.enqueue(doc.url)
                for item in engine.state['queue']:
                    if item['url']==doc.url:item['force_refresh']=True
        # Refresh views before continuing the old frontier.
        engine.state['queue'].sort(key=lambda item:0 if 'v=' in item['url'] else 1)
        engine.discovery.checkpoint()
    state=engine.run(args.command,args.retry_failed)
    print(json.dumps({'run_id':state['run_id'],'status':state['status'],'sources':len(engine.store.documents()),
        'tasks':len(state['tasks']),'limitations':state['limitations']},ensure_ascii=False,indent=2))
    if state['status'] in ('BLOCKED','FAILED'):raise SystemExit(2)


if __name__=='__main__':main()
