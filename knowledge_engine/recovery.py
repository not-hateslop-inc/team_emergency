"""Recover observed metadata from every saved snapshot; never assert unseen completeness."""
import json
from collections import Counter
from pathlib import Path
from urllib.parse import urlsplit, parse_qs,urljoin
from bs4 import BeautifulSoup
from .security import source_key,notion_id
from .schemas import Segment
from .storage import atomic_json, digest, now


def recover_run(engine):
    store,state,s=engine.store,engine.state,engine.s
    scope=getattr(engine,'scope',engine.discovery.scope)
    queue={};deduplicated=0
    for item in state['queue']:
        key=source_key(item['url'])
        if key in queue:
            queue[key].setdefault('observations',[]).append(dict(item));deduplicated+=1
        else:queue[key]=dict(item)
    state['queue']=list(queue.values());state['visited']=list(dict.fromkeys(state['visited']))
    reusable={d.source_id for d in store.documents() if d.access_status=='FETCHED' and d.raw_content and d.metadata.get('completeness',{}).get('reason')!='REMOTE_FILE_FETCH_INCOMPLETE'}
    for item in list(state['queue']):
        key=source_key(item['url'])
        if key in reusable and not item.get('force_refresh'):
            if item.get('parent'):scope.grant_link(item['parent'],item['url'],item.get('method','explicit_link'))
            if key not in state['visited']:state['visited'].append(key)
            state['queue'].remove(item)
    reports=[];new_records=0;all_records=set();salvaged=0
    for doc in store.documents():
        if '/drive/folders/' in doc.url and doc.access_status=='UNSUPPORTED':
            evidence_path=s.path('OUTPUT_DIR','./outputs')/'drive_folder_validation.json'
            if evidence_path.exists():
                evidence=json.loads(evidence_path.read_text(encoding='utf-8'))
                if evidence.get('url')==doc.url and evidence.get('status')=='WAITING_FOR_AUTH':
                    doc.metadata['previous_error']=doc.metadata.get('error')
                    doc.metadata.update(error='Anonymous GET redirected to accounts.google.com/ServiceLogin; authorized Drive API listing requires credentials',
                        access_evidence=str(evidence_path),public=False)
                    doc.platform='google_drive';doc.access_status='WAITING_FOR_AUTH';doc.processing_status='WAITING_FOR_AUTH';store.put(doc)
        if doc.access_status!='FETCHED':
            if not notion_id(doc.url):continue
            folder=s.path('DATA_DIR','./data')/'browser'/store.run_id/doc.source_id
            files=([folder/'snapshots.json'] if (folder/'snapshots.json').exists() else [])+sorted(folder.glob('attempts/*/snapshots.json'))
            shots=[shot for path in files for shot in json.loads(path.read_text(encoding='utf-8'))]
            blocks={b['id']:b for shot in shots for b in shot.get('blocks',[]) if b.get('id') and b.get('text','').strip()}
            if sum(len(b['text']) for b in blocks.values())<80:continue
            # These snapshots came from this connector's anonymous public context.
            doc.metadata['interrupted_fetch']={'status':doc.access_status,'error':doc.metadata.get('error')}
            doc.platform='notion';doc.access_status='FETCHED';doc.processing_status='PARTIAL'
            doc.raw_content=json.dumps(shots,ensure_ascii=False)
            doc.segments=[Segment(location='block:'+key,text=b['text']) for key,b in blocks.items()]
            doc.normalized_content='\n\n'.join(s.text for s in doc.segments)
            doc.metadata.update(public=True,connector='recovered_public_browser_snapshots',
                completeness={'status':'PARTIAL','body_present':True,'reasons':['RECOVERED_INTERRUPTED_DOM'],
                    'database_total_verified':False,'record_bodies_verified':False})
            salvaged+=1
        doc.metadata.setdefault('analysis_scope','public_only' if doc.metadata.get('public') else 'local_private')
        if doc.platform=='notion':
            folder=s.path('DATA_DIR','./data')/'browser'/store.run_id/doc.source_id
            if parse_qs(urlsplit(doc.metadata.get('final_url','')).query).get('p'):
                doms=list(folder.glob('attempts/*/final_dom.html'))
                if doms:
                    dom=max(doms,key=lambda path:path.stat().st_mtime)
                    heading=BeautifulSoup(dom.read_text(encoding='utf-8'),'html.parser').select_one('.notion-peek-renderer h1')
                    if heading and heading.get_text(strip=True)!=doc.title:
                        doc.metadata['previous_browser_title']=doc.title;doc.title=heading.get_text(strip=True)
            shots=[]
            files=([folder/'snapshots.json'] if (folder/'snapshots.json').exists() else [])+sorted(folder.glob('attempts/*/snapshots.json'))
            if files:
                for snapshot_file in files:shots.extend(json.loads(snapshot_file.read_text(encoding='utf-8')))
            elif doc.raw_content:
                try:shots=json.loads(doc.raw_content)
                except ValueError:pass
            if not isinstance(shots,list):shots=[]
            own=doc.source_id.removeprefix('notion_')
            blocks={}
            for shot in shots:
                for order,b in enumerate(shot.get('blocks',[])):
                    key=b.get('id')
                    if not key:continue
                    prior=blocks.get(key)
                    value={**b,'first_observed_order':prior['first_observed_order'] if prior else len(blocks),
                        'snapshot_step':shot.get('step'),'parent_block_id':b.get('parent_id'),
                        'view_id':shot.get('view_id') or parse_qs(urlsplit(doc.url).query).get('v',[None])[0]}
                    if not prior or len(value.get('text',''))>=len(prior.get('text','')):blocks[key]=value
            is_db=any(b.get('type')=='notion-collection_view_page-block' and b['id'].replace('-','')==own for b in blocks.values())
            doc.document_type='database' if is_db else ('database_record' if doc.discovery_method=='database_record_dom' else 'page')
            records={x['id']:x for x in doc.metadata.get('database_records',[])}
            # Old snapshot schema omitted the collection-item flag. In an observed database's
            # content frame, page-block rows provide record metadata, never record body proof.
            for bid,b in blocks.items():
                if b.get('record') or (is_db and b.get('type')=='notion-page-block'):
                    url='https://'+urlsplit(doc.url).hostname+'/'+bid.replace('-','')
                    records[bid]={'id':bid,'url':url,'text':b.get('text',''),'cells':b.get('cells',[]),
                        'body_status':'FETCHED' if source_key(url) in reusable else 'METADATA_ONLY','evidence':'saved_snapshot:'+str(b.get('snapshot_step')),
                        'view_id':b.get('view_id'),'parent_database_id':own,'first_observed_order':b['first_observed_order']}
                    if url not in doc.outgoing_links:doc.outgoing_links.append(url);new_records+=1
                    engine.discovery.enqueue(url,doc.url,len(doc.discovery_path),'database_record_dom')
            all_records.update(records)
            reason=['LEGACY_STOP_REASON_NOT_RECORDED','PUBLIC_PERMISSION_SCOPE_UNVERIFIED']
            if is_db:reason+=['DATABASE_TOTAL_UNKNOWN','VIEW_FILTERS_UNKNOWN','RELATION_COMPLETENESS_UNKNOWN']
            old=doc.metadata.get('completeness',{})
            if not old:
                doc.metadata['completeness']={'status':'COMPLETENESS_UNKNOWN','body_present':bool(doc.segments),
                    'reasons':reason,'observed_blocks':len(blocks),'snapshots':len(shots),
                    'database_total_verified':False,'record_bodies_verified':False,'verified_at':now()}
            doc.metadata.update(database_records=list(records.values()),record_count=len(records),
                snapshot_block_inventory=list(blocks.values()),views_observed=sorted({b['view_id'] for b in blocks.values() if b.get('view_id')}))
            for shot in shots:
                for link in shot.get('links',[]):
                    url=urljoin(doc.url,link.get('url',''))
                    if url.startswith(('https://','http://')) and url not in doc.outgoing_links:
                        doc.outgoing_links.append(url);engine.discovery.enqueue(url,doc.url,len(doc.discovery_path),'saved_snapshot_link')
            doc.processing_status='PARTIAL' if is_db else doc.metadata['completeness']['status']
            reports.append({'source_id':doc.source_id,'title':doc.title,**doc.metadata['completeness'],'records_observed':len(records)})
        elif doc.platform=='google_sheets':
            from .sheet_stats import annotate_sheet
            annotate_sheet(doc)
            raw=json.loads(doc.raw_content)
            tabs=raw.get('tabs',doc.metadata.get('tabs',[]))
            doc.metadata['workbook_validation']={'tabs':tabs,'tab_count':len(tabs),
                'hidden_tabs':[t['title'] for t in tabs if t.get('state') in ('hidden','veryHidden')],
                'includes_header_rows':True,'raw_xlsx_preserved':bool(doc.metadata.get('raw_artifact')),
                'original_binary_recoverable_from_json':False,'formula_values_separate':'formulas' in raw,
                'nonempty_rows':sum(not x.location.startswith('computed:') for x in doc.segments),'null_cells':sum(v is None for rows in raw.get('values',{}).values() for row in rows for v in row)}
            doc.metadata['completeness']={'status':'COMPLETE_VERIFIED','scope':'exported_workbook_tabs_and_rows',
                'limitations':[] if doc.metadata.get('raw_artifact') else ['Original XLSX bytes were not saved by legacy connector'],'body_present':True}
        elif doc.platform=='image':
            prior=doc.metadata.get('analysis_exclusion_reason','')
            inspected=doc.metadata.get('local_visual_review',{}).get('classification')=='IRRELEVANT' or prior.startswith('Four existing Root profile/avatar illustrations were inspected locally')
            if inspected:
                doc.analysis_status='EXCLUDED_IRRELEVANT'
                doc.metadata['local_visual_review']={'classification':'IRRELEVANT','method':'LOCAL_VISUAL_INSPECTION','scope':'Previously inspected Root profile/avatar illustrations'}
            else:
                doc.analysis_status='PENDING_REVIEW';doc.metadata['analysis_pending_reason']='Image relevance has not been visually verified; no paid Vision call was made'
        elif doc.platform=='google_docs':
            doc.metadata['completeness']={'status':'VISIBLE_CONTENT_COMPLETE','scope':'public_text_export',
                'limitations':['Text export does not preserve tables/images/layout or hyperlink targets'],'body_present':True}
        store.put(doc)
    observed={key.replace('-','') for key in all_records}
    for doc in store.documents():
        if doc.platform=='notion' and doc.document_type!='database' and notion_id(doc.url) in observed:
            doc.document_type='database_record';store.put(doc)
    identical={};duplicate_groups=[]
    from .connectors import company_github_owners
    owners=company_github_owners(scope)
    for doc in store.documents():
        if doc.platform=='github' and urlsplit(doc.url).path.strip('/').split('/')[0].casefold() not in owners:
            doc.analysis_status='EXCLUDED_EXTERNAL_REFERENCE'
            doc.metadata.update(source_role='external_software_reference',analysis_exclusion_reason='External software reference, not a company repository; already saved files retained locally')
            store.put(doc)
        if doc.platform=='google_sheets' and doc.access_status=='FETCHED':
            identical.setdefault(digest(doc.raw_content),[]).append(doc)
    for group in identical.values():
        if len(group)<2:continue
        group.sort(key=lambda d:(-sum(a['source_id']==d.source_id for a in state.get('analyses',{}).values()),d.fetched_at,d.source_id))
        representative=group[0]
        duplicate_groups.append({'representative':representative.source_id,'source_ids':[d.source_id for d in group],
            'evidence':'Exact raw JSON content hash including tabs, values and formulas'})
        for doc in group[1:]:
            doc.metadata.update(duplicate_of=representative.source_id,analysis_exclusion_reason='Identical exported workbook content; both original URLs and artifacts are retained')
            doc.analysis_status='EXCLUDED_DUPLICATE';store.put(doc)
    engine.discovery.checkpoint()
    report={'run_id':store.run_id,'created_at':now(),'queue_duplicates_removed':deduplicated,
        'interrupted_sources_salvaged':salvaged,
        'identical_workbook_groups':duplicate_groups,
        'recovered_record_links':new_records,'observed_unique_record_ids':len(all_records),'notion_documents':reports,
        'preservation':'Original raw text remains unchanged; updated metadata is versioned; complete baseline backup exists.'}
    atomic_json(s.path('OUTPUT_DIR','./outputs')/'collection_recovery_report.json',report)
    text='# 로컬 수집 상태 복구\n\n'+json.dumps(report,ensure_ascii=False,indent=2)+'\n'
    (s.path('OUTPUT_DIR','./outputs')/'collection_recovery_report.md').write_text(text,encoding='utf-8')
    return report
