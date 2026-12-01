"""Reuse extraction only for exact public Notion text copies in one workspace.

No model calls or semantic similarity. Every citation is checked against both
original and target blocks, and full ordered text/title equality is required.
"""
import copy
import json
from collections import defaultdict
from .storage import digest
from .schemas import DocumentAnalysis,SourceDocument


def reuse_collection_metadata_updates(settings,store,state,documents):
    from .analysis import analysis_chunks,document_analysis_spec
    if not hasattr(store,'db'):return 0
    updated=0
    for doc in documents:
        if doc.access_status!='FETCHED' or not doc.metadata.get('public') or doc.analysis_status.startswith('EXCLUDED'):continue
        pending=[]
        for chunk in analysis_chunks(doc,settings,state):
            entry=state['analyses'].get(chunk['chunk_id'])
            if entry and entry.get('fingerprint')!=document_analysis_spec(chunk,settings,state)[0]:pending.append(chunk)
        if not pending:continue
        rows=store.db.execute('SELECT value FROM sources WHERE id=? UNION SELECT value FROM source_versions WHERE id=?',
            (doc.source_id,doc.source_id)).fetchall()
        for row, in rows:
            try:previous=SourceDocument.model_validate_json(row)
            except ValueError:continue
            if previous.content_hash!=doc.content_hash:continue
            old={c['chunk_id']:c for c in analysis_chunks(previous,settings,state)}
            for chunk in list(pending):
                key=chunk['chunk_id'];before=old.get(key);entry=state['analyses'][key]
                if not before or before==chunk:continue
                if {k:v for k,v in before.items() if k!='collection_completeness'}!={k:v for k,v in chunk.items() if k!='collection_completeness'}:continue
                if entry.get('fingerprint')!=document_analysis_spec(before,settings,state)[0]:continue
                state.setdefault('analysis_history',{}).setdefault(key,[]).append(copy.deepcopy(entry))
                entry['fingerprint']=document_analysis_spec(chunk,settings,state)[0]
                entry['collection_metadata_reuse']={'method':'UNCHANGED_ANALYSIS_INPUT_EXCEPT_COLLECTION_COMPLETENESS',
                    'fresh_model_call':False,'note':'Content facts retained; collection completeness is verified separately. Older missing-information caveats remain conservative.'}
                pending.remove(chunk);updated+=1
            if not pending:break
    if updated:store.event('analysis_collection_metadata_reused',{'chunks':updated,'paid_calls':0})
    return updated


def reuse_identical_analyses(settings,store,state,documents=None):
    from .analysis import analysis_chunks,document_analysis_spec
    documents=documents if documents is not None else store.documents()
    metadata_updates=reuse_collection_metadata_updates(settings,store,state,documents)
    grouped=defaultdict(list)
    for doc in documents:
        if doc.platform!='notion' or doc.access_status!='FETCHED' or not doc.metadata.get('public') or not doc.segments:continue
        if doc.document_type=='database' or doc.analysis_status.startswith('EXCLUDED'):continue
        if len({s.location for s in doc.segments})!=len(doc.segments):continue
        if doc.metadata.get('analysis_locations') is not None:continue
        signature=digest(json.dumps([doc.title,[s.text for s in doc.segments]],ensure_ascii=False))
        grouped[signature].append(doc)
    reused=0;links=[]
    for signature,group in grouped.items():
        if len(group)<2:continue
        current={d.source_id:list(analysis_chunks(d,settings,state)) for d in group}
        def available(doc):
            return sum(c['chunk_id'] in state['analyses'] and not state['analyses'][c['chunk_id']].get('reused_from') for c in current[doc.source_id])
        source=max(group,key=available)
        if not available(source):continue
        for target in group:
            if target.source_id==source.source_id:continue
            original=current[source.source_id];destination=current[target.source_id]
            if len(original)!=len(destination):continue
            locations={a.location:b.location for a,b in zip(source.segments,target.segments)}
            source_text={s.location:s.text for s in source.segments};target_text={s.location:s.text for s in target.segments}
            copied=[]
            for old,new in zip(original,destination):
                if new['chunk_id'] in state['analyses'] or old['chunk_id'] not in state['analyses']:continue
                template=state['analyses'][old['chunk_id']]
                if template.get('reused_from') or template.get('fingerprint')!=document_analysis_spec(old,settings,state)[0]:continue
                if [(p['text'],p.get('offset',0)) for p in old['parts']]!=[(p['text'],p.get('offset',0)) for p in new['parts']]:continue
                value=copy.deepcopy(template['result']);valid=True
                def rebase(item):
                    nonlocal valid
                    if isinstance(item,dict):
                        if 'source_id' in item and 'quote' in item:
                            loc=item.get('location');mapped=locations.get(loc)
                            if item['source_id']!=source.source_id or not item['quote'] or item['quote'] not in source_text.get(loc,'') or item['quote'] not in target_text.get(mapped,''):
                                valid=False;return
                            item.update(source_id=target.source_id,location=mapped)
                        if 'source_location' in item:
                            if item['source_location'] not in locations:valid=False;return
                            item['source_location']=locations[item['source_location']]
                        for part in item.values():rebase(part)
                    elif isinstance(item,list):
                        for part in item:rebase(part)
                rebase(value)
                if not valid:continue
                DocumentAnalysis.model_validate(value)
                state.setdefault('analysis_prompt_versions',{})[new['chunk_id']]=template.get('prompt_version','legacy')
                fingerprint,version,_=document_analysis_spec(new,settings,state)
                state['analyses'][new['chunk_id']]={'source_id':target.source_id,'chunk':new['chunk_id'],
                    'parent_chunk':new.get('parent_chunk'),'fingerprint':fingerprint,'prompt_version':version,'result':value,
                    'reused_from':{'source_id':source.source_id,'chunk_id':old['chunk_id'],'signature':signature,
                        'method':'EXACT_TITLE_ORDERED_SEGMENT_TEXT_AND_VERIFIED_CITATION_REBASE'}}
                copied.append(new['chunk_id']);reused+=1
            if copied:
                complete=all(c['chunk_id'] in state['analyses'] for c in destination)
                target.analysis_status='ANALYZED' if complete else 'PARTIAL'
                target.metadata['analysis_reuse']={'source_id':source.source_id,'text_signature':signature,
                    'chunks':copied,'complete':complete,'fresh_model_call':False,'independent_review':False}
                store.put(target)
                state.setdefault('analysis_accounting',{})[target.source_id]={'status':target.analysis_status,
                    'chunks':sum(c['chunk_id'] in state['analyses'] for c in destination),
                    'work_signals':sum(len(state['analyses'][c['chunk_id']]['result']['task_signals']) for c in destination if c['chunk_id'] in state['analyses']),
                    'reused_from':source.source_id}
                links.append({'source_id':target.source_id,'original_source_id':source.source_id,'chunks':len(copied)})
    if links:store.event('exact_analysis_reuse',{'reused_chunks':reused,'sources':links,'paid_calls':0})
    return {'reused_chunks':reused,'sources':links,'collection_metadata_updates':metadata_updates,'paid_calls':0}


def restore_cited_tasks(store,state,snapshot_state,snapshot_run):
    """Retain old definitions after version changes only as review-pending results."""
    from .schemas import TaskDefinition
    from .analysis import validate_tasks
    docs={d.source_id:d for d in store.documents()};existing={t['task_id'] for t in state['tasks']}
    restored=[];rejected=[]
    for task in snapshot_state['tasks']:
        if task['task_id'] in existing:continue
        proof=[]
        def collect(item):
            if isinstance(item,dict):
                if {'source_id','location','quote'}<=set(item):proof.append(item)
                for part in item.values():collect(part)
            elif isinstance(item,list):
                for part in item:collect(part)
        collect(task);valid=bool(proof)
        for cite in proof:
            doc=docs.get(cite['source_id']);allowed=doc.metadata.get('analysis_locations') if doc else None
            text=next((s.text for s in doc.segments if s.location==cite['location']),'') if doc else ''
            valid=valid and bool(doc and doc.access_status=='FETCHED' and doc.metadata.get('public') and
                not doc.analysis_status.startswith('EXCLUDED') and cite['quote'] and cite['quote'] in text and
                (allowed is None or cite['location'] in allowed))
        if not valid:rejected.append(task['task_id']);continue
        TaskDefinition.model_validate(task)
        state['tasks'].append(copy.deepcopy(task));existing.add(task['task_id']);restored.append(task['task_id'])
        original=snapshot_state.get('reviews',{}).get(task['task_id'])
        if original:
            value=copy.deepcopy(original)
            if value['verdict']=='SUPPORTED':value['verdict']='PARTIAL'
            value['field_findings'].append('Source versions changed after the saved analysis. Every cited source/location/quote still exists in the current corpus; independent semantic revalidation of the updated versions is pending.')
            state['reviews'][task['task_id']]=value
        state.setdefault('task_source_version_review',{})[task['task_id']]={'snapshot_run':snapshot_run,
            'exact_current_citations_verified':True,'independent_semantic_revalidation':'PENDING'}
        state.setdefault('review_fingerprints',{}).pop(task['task_id'],None)
    state['evidence_validation']=validate_tasks(state['tasks'],list(docs.values()))
    if restored:store.event('version_changed_task_citations_revalidated',{'restored_as_partial':restored,'rejected':rejected,'paid_calls':0})
    return {'restored_as_partial':restored,'rejected':rejected,'paid_calls':0}
