"""Read-only specialized local tools over the authorized company corpus."""
import re
from .security import PolicyError
from .retrieval import chunks,HybridSearch


def specs():
    text={'type':'string'}
    definitions=[]
    for name in ('search_knowledge','search_by_identifier','search_by_title','search_by_keyword','search_by_embedding'):
        definitions.append((name,'Search saved authorized company sources; no remote requests.',{'query':text}))
    for name in ('get_document','get_document_evidence','get_related_documents','get_database_relations'):
        definitions.append((name,'Read saved authorized source evidence, links or relations.',{'source_id':text}))
    definitions.extend([
        ('query_database','Filter observed database records; distinguish row metadata from fetched body.',{'source_id':text,'query':text}),
        ('search_repository_files','Search saved company repository files by path or text.',{'source_id':text,'query':text}),
        ('read_repository_file','Read an exact locally fetched repository file location.',{'source_id':text,'location':text}),
        ('query_spreadsheet','Read deterministic workbook summaries and column headers; applicant rows stay local.',{'source_id':text,'tab':text}),
        ('search_calendar_by_identifier','Find bounded fetched events by an exact source identifier.',{'identifier':text}),
        ('get_unresolved_references','List unresolved references already observed in company sources.',{})])
    return definitions


def execute(controller,name,args):
    names={n for n,_,_ in specs()}
    if name not in names:raise PolicyError('Unknown specialized tool')
    documents=[d for d in controller.store.documents() if d.metadata.get('public') and d.access_status=='FETCHED' and not d.analysis_status.startswith('EXCLUDED') and controller.scope.allows(d.url)]
    by_id={d.source_id:d for d in documents}
    def parts(doc):
        return [{'source_id':doc.source_id,'url':doc.url,'title':doc.title,**p} for c in chunks(doc,controller.s) for p in c['parts']]
    def matches(text,query,exact=False):
        return bool(re.search(r'(?<![\w-])'+re.escape(query)+r'(?![\w-])',text,re.I)) if exact else query.casefold() in text.casefold()
    if name=='get_unresolved_references':return [r for r in controller.state.get('references',[]) if r.get('evidence_status')!='RESOLVED']
    if name.startswith('search_by_') or name=='search_knowledge':
        query=args['query']
        if name in ('search_knowledge','search_by_embedding'):
            fingerprint='retrieval:'+str(sorted((d.source_id,d.content_hash) for d in documents))
            if getattr(controller,'_retrieval_key',None)!=fingerprint:
                controller._retrieval=HybridSearch(controller.s,controller.store,controller.state,controller.provider)
                controller._retrieval_key=fingerprint
            if name=='search_by_embedding' and not controller._retrieval.vectors:controller._retrieval.index()
            results=controller._retrieval.search(query,embedding=name=='search_by_embedding')
            return [{k:v for k,v in r.items() if k not in ('text','column_headers','collection_completeness')} for r in results if r['source_id'] in by_id]
        found=[]
        for doc in documents:
            if name=='search_by_title' and query.casefold()!=doc.title.casefold():continue
            excerpts=[p for p in parts(doc) if matches(p['text'],query,name=='search_by_identifier')]
            if excerpts or name=='search_by_title':found.append({'source_id':doc.source_id,'title':doc.title,'url':doc.url,'evidence':excerpts[:3]})
        return found[:20]
    if name=='search_calendar_by_identifier':
        return [p for d in documents if d.platform=='google_calendar' for p in parts(d) if matches(p['text'],args['identifier'],True)][:30]
    doc=by_id.get(args.get('source_id'))
    if not doc:return {'error':'Source is not fetched, public, or authorized for analysis'}
    if name in ('get_document','get_document_evidence'):return {'source_id':doc.source_id,'parts':parts(doc),'links':doc.outgoing_links}
    if name=='get_related_documents':
        edges=[e for e in controller.state.get('edges',[]) if doc.source_id in (e['source'],e['target'])]
        ids={e['target'] for e in edges}|{e['source'] for e in edges}
        return [{'source_id':d.source_id,'title':d.title,'url':d.url} for d in documents if d.source_id in ids and d.source_id!=doc.source_id]
    if name=='get_database_relations':return {'relations':doc.relations,'completeness':doc.metadata.get('completeness',{}),'unverified_public_view_relations':not bool(doc.relations)}
    if name=='query_database':
        rows=[]
        for record in doc.metadata.get('database_records',[]):
            if args['query'] and not matches(record.get('text',''),args['query']):continue
            key='notion_'+record['id'].replace('-','')
            rows.append({**record,'body_status':'FETCHED' if key in by_id else 'METADATA_ONLY'})
        return {'observed_records':rows,'whole_database_total_known':False,'view_scope':doc.metadata.get('views_observed',[])}
    if name=='query_spreadsheet':
        if doc.platform!='google_sheets':return {'error':'Not a spreadsheet'}
        return {'summaries':[x for x in doc.metadata.get('structured_summaries',[]) if not args['tab'] or x['tab']==args['tab']],
            'headers':doc.metadata.get('column_headers',{}),'privacy_mode':doc.metadata.get('privacy_mode'),'scope':doc.metadata.get('analysis_scope_note')}
    if name in ('search_repository_files','read_repository_file'):
        if doc.platform!='github':return {'error':'Not a fetched repository'}
        return [p for p in parts(doc) if (p['location']==args['location'] if name=='read_repository_file' else matches(p['location']+' '+p['text'],args['query']))][:15]
    raise PolicyError('Unsupported local tool')
