"""Evidence-bearing graph from observed links, exact identifiers, and reviewed AI claims."""
import re
from .storage import digest
from .schemas import TASK_FIELDS
from .analysis_scope import in_analysis_scope


def build_graph(documents,state):
    nodes={};edges=[]
    excluded=set(state.get('analysis_excluded_source_ids',[]))
    documents=[d for d in documents if d.source_id not in excluded and in_analysis_scope(d)]
    def node(key,kind,label,**extra):nodes.setdefault(key,{'id':key,'type':kind,'label':label,**extra});return key
    def edge(source,target,kind,evidence=None,inferred=False,validation='OBSERVED'):
        if source in excluded or target in excluded:return
        value={'source':source,'target':target,'type':kind,'original':not inferred,'inferred':inferred,
               'evidence':evidence or [],'validation_status':validation}
        if value not in edges:edges.append(value)
    for doc in documents:
        kind={'google_sheets':'Spreadsheet','google_calendar':'Calendar','github':'Repository'}.get(doc.platform,'Document')
        if doc.document_type=='database':kind='Database'
        elif doc.document_type=='database_record':kind='DatabaseRecord'
        node(doc.source_id,kind,doc.title,url=doc.url,content_status=doc.processing_status)
        reuse=doc.metadata.get('analysis_reuse',{})
        if reuse.get('complete'):
            edge(doc.source_id,reuse['source_id'],'TEXT_IDENTICAL_TO',
                [{'text_signature':reuse['text_signature'],'method':'exact_ordered_segment_text_and_citation_rebase'}])
        if doc.parent_id:edge(doc.source_id,doc.parent_id,'CHILD_OF',doc.discovery_evidence)
        for record in doc.metadata.get('database_records',[]):
            rid='notion_'+record['id'].replace('-','')
            if rid in excluded:continue
            node(rid,'DatabaseRecord',record.get('text','').split('\n')[0][:100],url=record['url'],body_status=record.get('body_status','METADATA_ONLY'))
            edge(rid,doc.source_id,'CHILD_OF',[{'source_id':doc.source_id,'location':'block:'+record['id']}])
        for relation in doc.relations:
            from .security import source_key
            target=source_key(relation['target_url'])
            property_name=relation.get('property','')
            kind={'이전 버전':'PREVIOUS_VERSION','다음 버전':'NEXT_VERSION','선수 세션':'DEPENDS_ON','후속 세션':'PRECEDES','관련 문서':'REFERENCES'}.get(property_name,'REFERENCES')
            edge(doc.source_id,target,kind,[{'source_id':doc.source_id,'property':property_name}])
        for segment in doc.segments:
            for identifier in set(re.findall(r'\bEDU-\d{4}-H[12]-\d{2}\b',segment.text)):
                ident=node('identifier:'+identifier,'EducationSession',identifier)
                target=doc.source_id
                if doc.platform=='google_calendar':
                    target=node('event:'+digest(segment.location)[:24],'CalendarEvent',segment.text[:100],location=segment.location,source_id=doc.source_id)
                    edge(target,doc.source_id,'BELONGS_TO')
                edge(target,ident,'REFERENCES',[{'source_id':doc.source_id,'location':segment.location,'quote':identifier}])
                if doc.platform=='github':edge(ident,doc.source_id,'HAS_REPOSITORY',[{'source_id':doc.source_id,'location':segment.location,'quote':identifier}])
                if doc.platform=='google_calendar':edge(ident,target,'SCHEDULED_AT',[{'source_id':doc.source_id,'location':segment.location,'quote':identifier}])
            for identifier in set(re.findall(r'\bEVT-\d{3,}\b',segment.text)):
                event=node('event_identifier:'+identifier,'Event',identifier)
                edge(doc.source_id,event,'REFERENCES',[{'source_id':doc.source_id,'location':segment.location,'quote':identifier}])
    for e in state.get('edges',[]):edge(e['source'],e['target'],e['type'],[{'url':e.get('evidence_url')}],e.get('inferred',False))
    org=state.get('organization') or {}
    company=node('company:'+digest(state.get('root_url',''))[:16],'Company',org.get('company_name') or '회사명 확인 필요')
    for department in org.get('departments',[]):
        did=node('department:'+digest(department['name'])[:16],'Department',department['name'])
        edge(did,company,'BELONGS_TO',department['purpose']['evidence'],True,'PENDING_REVIEW')
        for role in department.get('roles',[]):
            role_id=node('role:'+digest(role)[:16],'Role',role);edge(role_id,did,'BELONGS_TO',inferred=True,validation='PENDING_REVIEW')
    for task in state.get('tasks',[]):
        tid=node(task['task_id'],'Task',task['task_name']['value'])
        verdict=state.get('reviews',{}).get(tid,{}).get('verdict','PENDING_REVIEW')
        if task.get('department_name'):
            did=node('department:'+digest(task['department_name'])[:16],'Department',task['department_name'])
            edge(did,tid,'RESPONSIBLE_FOR',task.get('classification_evidence',[]),True,verdict)
        for role in task.get('owner_roles',[]):
            role_id=node('role:'+digest(role)[:16],'Role',role)
            edge(role_id,tid,'RESPONSIBLE_FOR',task.get('classification_evidence',[]),True,verdict)
        for collaborator in task.get('collaborating_departments',[]):
            other=node('department:'+digest(collaborator)[:16],'Department',collaborator)
            edge(other,tid,'PARTICIPATES_IN',task.get('classification_evidence',[]),True,verdict)
            if task.get('department_name'):edge(did,other,'COOPERATES_WITH',task.get('classification_evidence',[]),True,verdict)
        for field in TASK_FIELDS:
            facts=task[field] if isinstance(task[field],list) else [task[field]]
            for i,fact in enumerate(facts):
                for citation in fact['evidence']:edge(tid,citation['source_id'],'HAS_EVIDENCE',[{**citation,'field':field}],True,verdict)
                kind={'related_internal_data_and_policies':('Policy','GOVERNED_BY'),'trigger_and_requirements':('Requirement','REQUIRES'),
                      'procedure':('Process','RELATED_TO'),'deliverables_and_results':('Deliverable','PRODUCES')}.get(field)
                if kind and fact['status']!='UNKNOWN':
                    fid=node(tid+':'+field+':'+str(i),kind[0],fact['value'])
                    edge(tid,fid,kind[1],fact['evidence'],True,verdict)
    missing=[e for e in edges if e['source'] not in nodes or e['target'] not in nodes]
    corpus={d.source_id:{s.location:s.text for s in d.segments} for d in documents};bad=[]
    for index,e in enumerate(edges):
        for cite in e['evidence']:
            if 'quote' in cite and cite.get('source_id'):
                original=corpus.get(cite['source_id'],{}).get(cite.get('location'),None)
                if original is None or not cite['quote'] or cite['quote'] not in original:bad.append({'edge_index':index,'citation':cite,'reason':'unknown_location_or_quote_not_present'})
    return {'nodes':list(nodes.values()),'edges':edges,'validation':{'dangling_edges':missing,'citation_issues':bad,
        'exact_identifier_links':sum(e['type']=='REFERENCES' for e in edges),'note':'Identifier co-reference does not prove workflow identity; AI edges retain review verdicts.'}}
