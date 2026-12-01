"""Re-index actual row IDs in saved DOM without contacting a remote service."""
from pathlib import Path
import sys
from urllib.parse import urlsplit
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from bs4 import BeautifulSoup
from config import Settings
from knowledge_engine.service import Engine
from knowledge_engine.security import notion_id, source_key
from knowledge_engine.export import export_run


def reindex(engine):
    total=0
    for doc in engine.store.documents():
        if doc.platform!='notion' or doc.access_status!='FETCHED':continue
        path=engine.s.path('DATA_DIR','./data')/'browser'/engine.store.run_id/doc.source_id/'final_dom.html'
        if not path.exists():continue
        soup=BeautifulSoup(path.read_text(encoding='utf-8'),'html.parser')
        own=notion_id(doc.url)
        database=any(e.get('data-block-id','').replace('-','')==own for e in soup.select('.notion-collection_view_page-block'))
        doc.document_type='database' if database else 'page'
        records=[]
        for element in soup.select('.notion-collection-item[data-block-id]'):
            rid=element['data-block-id'];u=f'https://{urlsplit(doc.url).hostname}/'+rid.replace('-','')
            records.append({'id':rid,'url':u,'text':element.get_text('\n',strip=True),
                            'cells':[c.get_text('\n',strip=True) for c in element.select('.notion-table-view-cell')]})
            if u not in doc.outgoing_links:doc.outgoing_links.append(u)
            engine.discovery.enqueue(u,doc.url,len(doc.discovery_path),'database_record_dom')
        doc.metadata.update(database_records=records,record_count=len(records))
        total+=len(records)
        engine.store.put(doc)
    engine.discovery.checkpoint()
    return total


if __name__=='__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    import argparse
    p=argparse.ArgumentParser();p.add_argument('--run-id',required=True);args=p.parse_args()
    e=Engine(Settings(),run_id=args.run_id,resume=True)
    try:
        count=reindex(e)
        e.state['status']='PARTIAL'
        export_run(e.s,e.store,e.state)
        print(f'Observed database rows re-indexed: {count}; queued resources: {len(e.state["queue"])}')
    finally:e.router.close()
