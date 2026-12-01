import re
import json
from .storage import digest
from .analysis_scope import in_analysis_scope


def resolve_references(state,documents):
    documents=[doc for doc in documents if doc.metadata.get('public') and in_analysis_scope(doc) and not doc.analysis_status.startswith('EXCLUDED')]
    corpus=digest(json.dumps(sorted((d.source_id,d.content_hash,d.title,d.access_status,bool(d.segments)) for d in documents)))
    previous_corpus=state.get('reference_resolution_corpus')
    # Resolution runs after every document during resume. Reuse unchanged local
    # evidence rather than scanning the entire corpus again for every reference.
    indexes=None
    for ref in state.get('references',[]):
        if state.get('analysis_allowed_source_ids') is not None:
            ref['excluded_from_current_scope']=ref.get('source_document_id') not in state['analysis_allowed_source_ids']
            if ref['excluded_from_current_scope']:continue
        title=(ref.get('candidate_title') or '').strip().casefold()
        identifiers=[i for i in ref.get('identifiers',[]) if re.fullmatch(r'[A-Z]{2,8}-\d{4}-[A-Z0-9]+-\d+',i)]
        platform=(ref.get('candidate_platform') or '').casefold()
        query=digest(json.dumps([title,identifiers,platform]))
        if previous_corpus==corpus and ref.get('resolution_query_fingerprint')==query:continue
        if indexes is None:
            indexes={d.source_id:set(re.findall(r'(?<![\w-])[A-Z]{2,8}-\d{4}-[A-Z0-9]+-\d+(?![\w-])',d.normalized_content)) for d in documents}
        matches=[]
        for doc in documents:
            if not doc.metadata.get('public'):continue
            exact_title=bool(title and title==doc.title.strip().casefold())
            ids=[i for i in identifiers if i in indexes[doc.source_id]]
            if exact_title or ids:
                matches.append({'source_id':doc.source_id,'url':doc.url,'title':doc.title,
                    'access_status':doc.access_status,'body_present':bool(doc.segments),
                    'match':'EXACT_TITLE' if exact_title else 'EXACT_IDENTIFIER','identifiers':ids})
        # An exact observed title is stronger than an incidental identifier mention
        # in a broad index, repository or calendar containing many sessions.
        exact=[m for m in matches if m['match']=='EXACT_TITLE']
        if exact:matches=exact
        preferred=[]
        for match in matches:
            doc=next(d for d in documents if d.source_id==match['source_id'])
            if (platform and (doc.platform in platform or ('calendar' in platform and doc.platform=='google_calendar'))):preferred.append(match)
        if preferred:matches=preferred
        ref['resolution_candidates']=matches
        accessible=[m for m in matches if m['access_status']=='FETCHED' and m['body_present']]
        if len(accessible)==1:status='RESOLVED'
        elif len(accessible)>1:status='AMBIGUOUS'
        elif matches:status='PARTIALLY_RESOLVED'
        else:status='NOT_FOUND'
        ref['evidence_status']=status;ref['scope_status']='VERIFIED' if matches else 'UNVERIFIED'
        ref['resolution_fingerprint']=digest(str([(m['source_id'],m['access_status']) for m in matches]))
        ref['resolution_query_fingerprint']=query
    state['reference_resolution_corpus']=corpus
