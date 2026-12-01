"""One permitted half-open browser probe, isolated from the active analysis Run.

Uses an already observed pending URL and existing cache. Never starts at Root,
modifies the original frontier, copies personal cookies, or retries a failed probe.
"""
import json
from pathlib import Path
import sys
import time
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from config import Settings
from knowledge_engine.storage import Store,now,atomic_json
from knowledge_engine.security import ScopePolicy,source_key
from knowledge_engine.browser import NotionBrowserConnector
from knowledge_engine.requests_control import RequestController,service_for

def main():
    sys.stdout.reconfigure(encoding='utf-8',errors='replace')
    s=Settings();original=Store(s,'20261127T023017_c616a71e');state=original.load_run()
    fetched={d.source_id for d in original.documents() if d.access_status=='FETCHED'}
    item=next(i for i in state['queue'] if service_for(i['url'])=='notion_public' and source_key(i['url']) not in fetched)
    rid='access_probe_'+now().replace(':','').replace('-','').split('.')[0]
    store=Store(s,rid);controller=RequestController(s,store);before=controller.state('notion_public')
    report={'probe_id':rid,'original_run':original.run_id,'url':item['url'],'before':before,'attempted':False}
    browser=NotionBrowserConnector(s,ScopePolicy(state['root_url'],state.get('grants')),store,headed=True,controller=controller)
    try:
        if before['circuit']=='OPEN' and (before.get('next_request_at') is None or time.time()<before['next_request_at']):
            report['status']='DEFERRED_UNTIL_ALLOWED'
        else:
            report['attempted']=True;doc=browser.fetch(item['url']);store.put(doc)
            report.update(status='FETCHED',source_id=doc.source_id,title=doc.title,blocks=len(doc.segments),
                          completeness=doc.metadata.get('completeness'),metadata=doc.metadata)
    except Exception as exc:report.update(status=getattr(exc,'status',type(exc).__name__),detail=s.redact(str(exc)))
    finally:
        browser.close();report['after']=controller.state('notion_public');report['metrics']=browser.metrics
        report['responses']=store.events('network_response');report['request_failures']=store.events('browser_request_failed')
        atomic_json('outputs/pending_access_probe.json',report)
    print(json.dumps({k:v for k,v in report.items() if k in ('probe_id','url','status','title','blocks','metrics','detail')},ensure_ascii=False))

if __name__=='__main__':main()
