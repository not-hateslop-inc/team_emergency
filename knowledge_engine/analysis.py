"""All-chunk extraction, hierarchical task synthesis, and independent evidence review."""
import json
import re
from pathlib import Path
from .schemas import DocumentAnalysis, Organization, TaskGroups, TaskDefinition, Review, TaskPatch, InventoryReview, TASK_FIELDS
from .retrieval import chunks, HybridSearch
from .discovery import SYSTEM
from .storage import digest
from .analysis_scope import in_analysis_scope


def analysis_chunks(doc,settings,state):
    for chunk in chunks(doc,settings):
        if chunk['chunk_id'] not in state.get('analysis_splits',[]):yield chunk;continue
        # Retry an overflowing input as smaller units, never regenerate the full input.
        parts=chunk['parts'];items=[];length=0;number=0
        for part in parts:
            for offset in range(0,len(part['text']),1500):
                value={**part,'text':part['text'][offset:offset+1500],'offset':part.get('offset',0)+offset}
                if items and length+len(value['text'])>1500:
                    text='\n'.join('['+p['location']+'] '+p['text'] for p in items)
                    yield {**chunk,'chunk_id':digest(chunk['chunk_id']+str(number)+text)[:24],
                        'parent_chunk':chunk['chunk_id'],'parts':items,'text':text,'location':items[0]['location']}
                    number+=1;items=[];length=0
                items.append(value);length+=len(value['text'])
        if items:
            text='\n'.join('['+p['location']+'] '+p['text'] for p in items)
            yield {**chunk,'chunk_id':digest(chunk['chunk_id']+str(number)+text)[:24],
                'parent_chunk':chunk['chunk_id'],'parts':items,'text':text,'location':items[0]['location']}


def document_analysis_spec(chunk,settings,state):
    key=chunk['chunk_id'];previous=state['analyses'].get(key,{})
    version=previous.get('prompt_version','legacy') if previous else state.setdefault('analysis_prompt_versions',{}).setdefault(key,'concise_v3')
    prompt=(Path(__file__).parent/'prompts/document_analysis.md').read_text(encoding='utf-8')
    supplement='document_analysis_concise.md' if version=='concise_v2' else 'document_analysis_concise_v3.md'
    instruction=prompt if version=='legacy' else prompt+'\n'+(Path(__file__).parent/'prompts'/supplement).read_text(encoding='utf-8')
    fingerprint=digest(json.dumps([chunk,instruction,DocumentAnalysis.model_json_schema(),settings.model('document'),settings.get('OPENAI_REASONING_EFFORT')],sort_keys=True,ensure_ascii=False))
    return fingerprint,version,instruction


def clustering_order(nodes,level,state):
    # Preserve completed batches exactly, then place lexically related candidates
    # together. UUID/hash order scattered equivalent work across paid batches.
    prefix=[];used=set()
    for batch in state.get('task_clustering_batches',{}).values():
        keys=batch['input_keys']
        if batch['level']==level and set(keys)<=set(nodes) and not set(keys)&used:
            prefix.extend(keys);used.update(keys)
    remaining=set(nodes)-used
    terms={k:set(re.findall(r'[^\W\d_]+',nodes[k]['name'].casefold())) for k in remaining}
    order=list(prefix)
    while remaining:
        seed=min(remaining,key=lambda k:(nodes[k]['name'].casefold(),k));base=terms[seed]
        ranked=sorted(remaining,key=lambda k:(-len(base&terms[k])/max(1,len(base|terms[k])),nodes[k]['name'].casefold(),k))
        batch=ranked[:20];order.extend(batch);remaining.difference_update(batch)
    return order


def task_definition_order(groups,signals):
    from collections import Counter,defaultdict,deque
    buckets=defaultdict(deque)
    for group in groups:
        departments=Counter(signals[k].get('department') for k in group['signal_ids'] if signals[k].get('department'))
        label=departments.most_common(1)[0][0] if departments else ''
        buckets[label].append(group)
    ordered=[]
    # Scheduling only: final ownership still requires field-level citations.
    while any(buckets.values()):
        for key in sorted(buckets,key=lambda k:(not bool(k),k)):
            if buckets[key]:ordered.append(buckets[key].popleft())
    return ordered


def validate_tasks(tasks,documents):
    from .security import canonical,source_key,PolicyError
    corpus={d.source_id:{s.location:s.text for s in d.segments if d.metadata.get('analysis_locations') is None or s.location in d.metadata['analysis_locations']} for d in documents if in_analysis_scope(d)}
    observed={source_key(d.url) for d in documents}
    for doc in documents:
        for url in doc.outgoing_links:
            try:observed.add(source_key(canonical(url)))
            except (ValueError,PolicyError):pass
    task_ids={t['task_id'] for t in tasks}
    results=[]
    for task in tasks:
        fields={}
        for field in TASK_FIELDS:
            facts=task[field] if isinstance(task[field],list) else [task[field]]
            issues=[];count=0
            for fact in facts:
                if fact['status']=='UNKNOWN':continue
                for url in re.findall(r'https?://[^\s<>\[\]()\"\']+',fact['value']):
                    try:known=source_key(canonical(url.rstrip('.,;:!?'))) in observed
                    except (ValueError,PolicyError):known=False
                    if not known:issues.append('unobserved_url')
                if not fact['evidence']:issues.append('missing_citation')
                for cite in fact['evidence']:
                    text=corpus.get(cite['source_id'],{}).get(cite['location'])
                    if text is None:issues.append('unknown_source_or_location')
                    elif not cite['quote'].strip() or cite['quote'] not in text:issues.append('quote_not_present')
                    else:count+=1
            fields[field]={'quote_checks_passed':count,'issues':issues,'status':'PENDING_SEMANTIC_REVIEW' if count and not issues else 'INSUFFICIENT'}
        metadata_issues=[]
        meta_cites=task.get('classification_evidence',[])
        if task.get('department_name') and not meta_cites:metadata_issues.append('missing_department_classification_citation')
        for name in ('approval_roles','review_roles'):
            for fact in task.get(name,[]):
                if fact['status']!='UNKNOWN' and not fact['evidence']:metadata_issues.append(name+':missing_citation')
                meta_cites=meta_cites+fact['evidence']
        for cite in meta_cites:
            text=corpus.get(cite['source_id'],{}).get(cite['location'])
            if text is None or not cite['quote'].strip() or cite['quote'] not in text:metadata_issues.append('metadata_quote_not_present')
        if sum(t['task_id']==task['task_id'] for t in tasks)>1:metadata_issues.append('duplicate_task_id')
        related=task.get('related_task_ids',[])+([task['parent_task_id']] if task.get('parent_task_id') else [])
        if any(tid not in task_ids or tid==task['task_id'] for tid in related):metadata_issues.append('invalid_related_task_id')
        results.append({'task_id':task['task_id'],'fields':fields,'metadata_issues':metadata_issues,
                        'note':'Exact quote presence is necessary but does not establish that a claim is entailed.'})
    return results


def compact_evidence(matches,limit=22000):
    result=[];size=0
    for match in matches:
        value={k:match[k] for k in ('source_id','source_url','title','parts') if k in match}
        encoded=len(json.dumps(value,ensure_ascii=False).encode())
        if size+encoded>limit:continue
        result.append(value);size+=encoded
    return result


def signal_source_catalog(signals,docs):
    ids=set()
    def walk(value):
        if isinstance(value,dict):
            if 'source_id' in value and 'quote' in value:ids.add(value['source_id'])
            for item in value.values():walk(item)
        elif isinstance(value,list):
            for item in value:walk(item)
    walk(signals)
    return [{'source_id':key,'title':docs[key].title,'url':docs[key].url} for key in sorted(ids)
        if key in docs and in_analysis_scope(docs[key]) and docs[key].metadata.get('public')]


def compact_signals(signals,force=False):
    if len(signals)<=4 and not force:return signals
    result={}
    for key,signal in signals.items():
        citations=[]
        for field in ('activity','trigger','inputs_and_policies','procedure','outputs'):
            value=signal.get(field,[]);facts=value if isinstance(value,list) else [value]
            for fact in facts:
                for citation in fact['evidence']:
                    value={**citation,'quote':citation['quote'][:120]}
                    if value not in citations:citations.append(value)
        result[key]={'task_hint':signal['task_hint'],'department':signal.get('department'),'roles':signal.get('roles',[]),
            'operational_status':signal.get('operational_status','REVIEW'),'activity':signal.get('activity',{}).get('value','')[:350],
            'trigger':signal.get('trigger',{}).get('value','')[:180],
            'procedure':[f['value'][:150] for f in signal.get('procedure',[])[:3]],
            'outputs':[f['value'][:150] for f in signal.get('outputs',[])[:3]],'evidence':citations[:2],
            'detail_scope':'Compact context; full facts and provenance remain in saved document analyses. Consult retrieved original evidence.'}
    return result


def citation_excerpts(task,docs):
    citations=[c for f in TASK_FIELDS for fact in (task[f] if isinstance(task[f],list) else [task[f]]) for c in fact['evidence']]
    citations+=task.get('classification_evidence',[])
    for field in ('approval_roles','review_roles'):
        citations.extend(c for fact in task.get(field,[]) for c in fact['evidence'])
    excerpts=[];seen=set()
    for cite in citations:
        doc=docs.get(cite['source_id'])
        if not doc or not doc.metadata.get('public') or not in_analysis_scope(doc):continue
        if doc.metadata.get('analysis_locations') is not None and cite['location'] not in doc.metadata['analysis_locations']:continue
        segment=next((s for s in doc.segments if s.location==cite['location']),None)
        if not segment:continue
        text=segment.text;offset=0
        if len(text)>3000:
            position=text.find(cite['quote'])
            if position<0:continue
            offset=max(0,position-450);text=text[offset:min(len(text),position+len(cite['quote'])+450)]
        key=(doc.source_id,segment.location,text)
        if key in seen:continue
        seen.add(key);excerpts.append({'source_id':doc.source_id,'title':doc.title,'url':doc.url,
            'location':segment.location,'text':text,'excerpt_offset':offset,'excerpt_of_original':len(text)!=len(segment.text)})
    return excerpts


class AnalysisPipeline:
    def __init__(self,s,store,state,provider,discovery):
        self.s,self.store,self.state,self.provider,self.discovery=s,store,state,provider,discovery

    def ask(self,purpose,data,schema,role='analysis'):
        return self.provider.structured_generate(self.messages(purpose,data),schema,role=role,purpose=purpose)

    def messages(self,purpose,data):
        prompt_file=Path(__file__).parent/'prompts'/f'{purpose}.md'
        prompt=prompt_file.read_text(encoding='utf-8') if prompt_file.exists() else purpose
        return [{'role':'system','content':SYSTEM+'\n'+prompt},
            {'role':'user','content':json.dumps(data,ensure_ascii=False)}]

    def save(self,phase=None):
        if phase:
            self.state['phase']=phase
            self.state['status']='VALIDATING' if phase=='VALIDATING' else 'ANALYZING'
        self.discovery.checkpoint()

    def run(self,extract_only=False):
        if self.s.flag('ENABLE_SECONDARY_VALIDATION'):
            self.state['limitations'].append('Secondary validation provider is not implemented; using the configured primary validation route')
        if not self.s.flag('ENABLE_LLM_DOCUMENT_ANALYSIS',True):
            self.state['limitations'].append('Document analysis disabled by configuration');return
        self.save('DOCUMENT_ANALYSIS')
        # Exhaustive extraction precedes retrieval. The provider sends at most the
        # configured three LLM requests concurrently; only this thread saves state.
        jobs=[];documents=self.store.documents()
        from .storage import now
        self.state['analysis_current_input_scope']={'evaluated_at':now(),
            'source_versions':{d.source_id:d.content_hash for d in documents if d.access_status=='FETCHED' and d.metadata.get('public') and not d.analysis_status.startswith('EXCLUDED')},
            'note':'Eligible input versions inspected for analysis or reuse; document accounting separately identifies completed, partial and pending analysis.'}
        from .analysis_reuse import reuse_identical_analyses
        reuse_identical_analyses(self.s,self.store,self.state,documents)
        for doc in documents:
            if doc.access_status!='FETCHED':continue
            selected=self.s.get('INCREMENTAL_SOURCE_IDS',None)
            if selected is not None and doc.source_id not in selected:continue
            if doc.analysis_status.startswith('EXCLUDED'):
                self.state.setdefault('analysis_accounting',{})[doc.source_id]={'status':doc.analysis_status,'reason':doc.metadata.get('analysis_exclusion_reason')};continue
            if not doc.metadata.get('public'):
                doc.analysis_status='BLOCKED';self.store.put(doc);continue
            for chunk in analysis_chunks(doc,self.s,self.state):
                key=chunk['chunk_id']
                fingerprint,version,instruction=document_analysis_spec(chunk,self.s,self.state)
                if key not in self.state['analyses'] or self.state['analyses'][key].get('fingerprint')!=fingerprint:
                    if self.state.get('analysis_failures',{}).get(key)!=fingerprint:jobs.append((doc,chunk,fingerprint,version,instruction))
        jobs.sort(key=lambda job:(not bool(re.search(r'규정|회의록|회고|정책|업무|채용|예산|정산|부서|회사',job[0].title)),job[0].source_id))
        messages=[[{'role':'system','content':SYSTEM+'\n'+instruction},{'role':'user','content':json.dumps(chunk,ensure_ascii=False)}]
            for _,chunk,_,_,instruction in jobs]
        if hasattr(self.provider,'structured_many'):
            results=self.provider.structured_many(messages,DocumentAnalysis,role='document',purpose='document_analysis')
        else:
            def serial():
                for i,m in enumerate(messages):
                    try:yield i,self.provider.structured_generate(m,DocumentAnalysis,role='document',purpose='document_analysis'),None
                    except RuntimeError as exc:yield i,None,exc
            results=serial()
        def bounded_results():
            from .providers import BudgetStop
            try:yield from results
            except BudgetStop as exc:
                if not str(exc).startswith('Document analysis allowance reached'):raise
                self.store.event('document_analysis_budget_deferred',{'reason':str(exc),'pending_chunks':len(jobs)})
                self.state['document_analysis_deferred']=str(exc)
        for i,result,error in bounded_results():
            doc,chunk,fingerprint,version,_=jobs[i];key=chunk['chunk_id']
            if error:
                structured=str(error).startswith(('Incomplete structured response','Structured schema validation failed'))
                if structured:
                    self.state.setdefault('analysis_failures',{})[key]=fingerprint
                    if 'parent_chunk' not in chunk:self.state.setdefault('analysis_splits',[]).append(key)
                self.store.event('analysis_chunk_deferred',{'source_id':doc.source_id,'chunk_id':key,
                    'reason':str(error),'smaller_units_scheduled':structured and 'parent_chunk' not in chunk})
            else:
                previous=self.state['analyses'].get(key)
                if previous and previous.get('fingerprint')!=fingerprint:
                    self.state.setdefault('analysis_history',{}).setdefault(key,[]).append(previous)
                doc.metadata.pop('analysis_reuse',None)
                self.state['analyses'][key]={'source_id':doc.source_id,'chunk':key,'parent_chunk':chunk.get('parent_chunk'),
                    'fingerprint':fingerprint,'prompt_version':version,'result':result.model_dump()}
            current=list(analysis_chunks(doc,self.s,self.state))
            complete=sum(c['chunk_id'] in self.state['analyses'] for c in current)
            doc.analysis_status='ANALYZED' if current and complete==len(current) else 'PARTIAL'
            self.state.setdefault('analysis_accounting',{})[doc.source_id]={'status':doc.analysis_status,'chunks':complete,
                'work_signals':sum(len(self.state['analyses'][c['chunk_id']]['result']['task_signals']) for c in current if c['chunk_id'] in self.state['analyses'])}
            self.store.put(doc)
            print(f'ANALYSIS {doc.source_id}: {complete}/{len(current)} chunks',flush=True)
            self.save()
        for doc in documents:
            if doc.access_status!='FETCHED' or not doc.metadata.get('public') or doc.analysis_status.startswith('EXCLUDED'):continue
            current=list(analysis_chunks(doc,self.s,self.state))
            missing=sum(c['chunk_id'] not in self.state['analyses'] for c in current)
            desired='PARTIAL' if missing else ('ANALYZED' if current else 'PENDING_REVIEW')
            if doc.analysis_status!=desired:
                doc.analysis_status=desired;self.store.put(doc)
            self.state.setdefault('analysis_accounting',{})[doc.source_id]={'status':doc.analysis_status,
                'chunks':sum(c['chunk_id'] in self.state['analyses'] for c in current),
                'work_signals':sum(len(self.state['analyses'][c['chunk_id']]['result']['task_signals']) for c in current if c['chunk_id'] in self.state['analyses'])}
        active={c['chunk_id'] for d in self.store.documents() if d.access_status=='FETCHED' and d.metadata.get('public') and not d.analysis_status.startswith('EXCLUDED') for c in analysis_chunks(d,self.s,self.state)}
        analyses=[a for key,a in sorted(self.state['analyses'].items()) if key in active]
        if extract_only:return analyses
        if not analyses:
            self.state['limitations'].append('No analyzable authorized public text');return
        if not self.s.flag('ENABLE_LLM_TASK_DISCOVERY',True):
            self.state['limitations'].append('Task discovery disabled by configuration');return
        self.save('ORGANIZATION_ANALYSIS')
        # Bounded hierarchy: departmental facts are consolidated in batches, then merged.
        summary_map={a['chunk']:{'source_id':a['source_id'],'departments':a['result']['department_candidates'],
                    'roles':a['result']['role_candidates'],'summary':a['result']['summary']} for a in analyses if not a.get('reused_from')}
        org_inputs={k:digest(json.dumps(v,ensure_ascii=False,sort_keys=True)) for k,v in summary_map.items()}
        old_inputs=self.state.get('organization_analysis_inputs',{})
        incremental=bool(old_inputs and self.state.get('organization') and all(org_inputs.get(k)==v for k,v in old_inputs.items()))
        summaries=[v for k,v in summary_map.items() if not incremental or k not in old_inputs]
        org_parts=[]
        if incremental:org_parts.append(self.state['organization'])
        for i in range(0,len(summaries),20):
            org_parts.append(self.ask('organization_analysis',summaries[i:i+20],Organization).model_dump())
        organization=self.ask('organization_analysis',org_parts,Organization) if len(org_parts)>1 else Organization.model_validate(org_parts[0])
        self.state['organization']=organization.model_dump();self.save('TASK_DISCOVERY')
        self.state['organization_analysis_inputs']=org_inputs
        signals={}
        contexts={}
        for a in analyses:
            if a.get('reused_from'):continue
            for j,sig in enumerate(a['result']['task_signals']):
                key=a['chunk']+':'+str(j);signals[key]=sig
                contexts[key]={'source_id':a['source_id'],'document_category':a['result']['document_category'],
                    'title':next((d.title for d in documents if d.source_id==a['source_id']),'')}
        groups=self.cluster_signals(signals,contexts)
        self.state['task_groups']=groups
        from .candidate_review import review_candidates
        groups=review_candidates(self,groups,signals,contexts)
        self.define_tasks(analyses,groups,signals)

    def run_cached_synthesis(self):
        if not self.s.flag('ENABLE_LLM_TASK_DISCOVERY',True):
            self.state['limitations'].append('Task discovery disabled by configuration');return
        from .cached_synthesis import cached_candidates
        analyses,groups,signals,scope=cached_candidates(self.s,self.store,self.state)
        if self.s.flag('TASK_FOCUS_MODE'):
            from .task_refinement import refine_portfolio
            return refine_portfolio(self,analyses,groups,signals)
        self.state['cached_synthesis_scope']=scope
        self.store.event('cached_synthesis',scope)
        self.save('TASK_DEFINITION')
        if not self.state.get('organization') or not groups:
            self.state['limitations'].append('Cached synthesis requires an existing organization and current-valid approved candidate evidence')
            return
        self.define_tasks(analyses,groups,signals,preserve_existing=True)

    def define_tasks(self,analyses,groups,signals,preserve_existing=False):
        if self.s.flag('TASK_FOCUS_MODE') and hasattr(self.provider,'structured_many'):
            from .task_batches import define_in_batches
            return define_in_batches(self,analyses,groups,signals)
        groups=task_definition_order(groups,signals)
        current_ids={'task_'+digest('|'.join(sorted(g['signal_ids'])))[:16] for g in groups}
        obsolete=[t for t in self.state['tasks'] if t['task_id'] not in current_ids and not preserve_existing]
        for t in obsolete:
            self.state.setdefault('task_history',[]).append({'task':t,'review':self.state.get('reviews',{}).pop(t['task_id'],None),'reason':'Signal groups changed with corpus; superseded candidate retained'})
        self.state['tasks']=[t for t in self.state['tasks'] if preserve_existing or t['task_id'] in current_ids]
        search=HybridSearch(self.s,self.store,self.state,self.provider)
        self.save('INDEXING')
        self.store.event('retrieval_policy',{'mode':'keyword_graph_first','embedding':'Build only when lexical retrieval returns no evidence or an embedding tool is explicitly selected'})
        self.save('TASK_DEFINITION')
        existing={t['task_id']:t for t in self.state['tasks']}
        docs={d.source_id:d for d in self.store.documents()}
        if self.s.flag('ENABLE_LLM_VALIDATION',True):
            for task in self.state['tasks']:
                self.save('VALIDATING');self.review_task(task,docs,search)
            self.save('TASK_DEFINITION')
        for group in groups:
            tid='task_'+digest('|'.join(sorted(group['signal_ids'])))[:16]
            if tid in existing:continue
            relevant=search.search(group['name'],embedding=False)
            if not relevant:relevant=search.search(group['name'])
            # Retrieval may contain unauthorized private text; filter again before the provider boundary.
            relevant=[c for c in relevant if docs[c['source_id']].metadata.get('public')]
            organization=self.state['organization']
            org_context={'company_name':organization.get('company_name'),'purpose':organization['purpose']['value'],
                'departments':[{'name':d['name'],'roles':d['roles'],
                    'responsibilities':[r['value'] for r in d['responsibilities']]} for d in organization['departments']],
                'note':'Derived organizational context only. Cite original signal or retrieved evidence for task ownership.'}
            data={'task_id':tid,'group':group,'signals':compact_signals({k:signals[k] for k in group['signal_ids']}),
                  'organization':org_context,'retrieved_evidence':compact_evidence(relevant),
                  'known_task_ids':sorted(existing)}
            data['source_catalog']=signal_source_catalog(data['signals'],docs)
            if self.s.flag('TASK_FOCUS_MODE'):
                data['review_checklist']='Use supplied source_url/title rather than claiming they are missing. Define common company work rather than one task per incident. Treat records of the modeled company within their stated scope. Distinguish participant missions from company operations. Scope-limited historical definitions remain archived and are not supplied as evidence.'
            failure_key=digest(json.dumps([data,self.s.model('analysis'),self.s.get('OPENAI_REASONING_EFFORT'),
                TaskDefinition.model_json_schema(),(Path(__file__).parent/'prompts/task_definition.md').read_text(encoding='utf-8')],sort_keys=True,ensure_ascii=False))
            if failure_key in self.state.get('task_definition_failures',[]):continue
            try:task=self.ask('task_definition',data,TaskDefinition)
            except RuntimeError as exc:
                if not str(exc).startswith(('Incomplete structured response','Structured schema validation failed')):raise
                self.state.setdefault('task_definition_failures',[]).append(failure_key)
                self.store.event('task_definition_deferred',{'task_id':tid,'reason':str(exc)})
                self.save();continue
            task.task_id=tid
            self.state['tasks'].append(task.model_dump());existing[tid]=task.model_dump();self.save()
            if self.s.flag('ENABLE_LLM_VALIDATION',True):
                self.save('VALIDATING');self.review_task(self.state['tasks'][-1],docs,search);self.save('TASK_DEFINITION')
        self.save('VALIDATING')
        self.state['evidence_validation']=validate_tasks(self.state['tasks'],self.store.documents())
        if not self.s.flag('ENABLE_LLM_VALIDATION',True):
            self.state['limitations'].append('Independent AI validation disabled by configuration');return
        for task in self.state['tasks']:self.review_task(task,docs,search)
        linked={c['source_id'] for task in self.state['tasks'] for f in TASK_FIELDS for fact in (task[f] if isinstance(task[f],list) else [task[f]]) for c in fact['evidence']}
        uncovered=[{'source_id':a['source_id'],'summary':a['result']['summary'],'task_signals':a['result']['task_signals']}
            for a in analyses if not a.get('reused_from') and a['source_id'] not in linked and a['result']['task_signals']]
        inventory=[{k:t[k] for k in ('task_id','department_name','task_name','definition_and_purpose','target_and_scope','operational_status')} for t in self.state['tasks']]
        if inventory and not self.s.flag('TASK_FOCUS_MODE'):
            from .inventory_review import review_inventory
            review_inventory(self,inventory,uncovered)
        elif inventory:
            self.state['task_inventory_scope_note']='Scoped portfolio consolidation performed before definitions; exhaustive unlinked-source inventory review is deferred to keep the MVP focused on department task editing and redefinition.'
        self.save('EXPORTING')

    def review_task(self,task,docs,search):
        self.state['evidence_validation']=validate_tasks(self.state['tasks'],self.store.documents())
        excerpts=citation_excerpts(task,docs)
        checks=next(c for c in self.state['evidence_validation'] if c['task_id']==task['task_id'])
        fingerprint=digest(json.dumps([task,excerpts,checks,self.s.model('validation'),self.s.get('OPENAI_REASONING_EFFORT'),
            (Path(__file__).parent/'prompts/evidence_validation.md').read_text(encoding='utf-8')],ensure_ascii=False,sort_keys=True))
        if self.state.setdefault('review_fingerprints',{}).get(task['task_id'])==fingerprint:return
        review=self.ask('evidence_validation',{'task':task,'original_evidence':excerpts,'deterministic_checks':checks},Review,role='validation')
        if (any(v['issues'] for v in checks['fields'].values()) or checks['metadata_issues']) and review.verdict=='SUPPORTED':
            review.verdict='PARTIAL';review.field_findings.append('원문 인용·위치의 결정론적 오류가 남아 있어 SUPPORTED로 확정할 수 없음')
        self.state['reviews'][task['task_id']]=review.model_dump();self.save()
        self.state['review_fingerprints'][task['task_id']]=fingerprint
        rounds=self.s.integer('TASK_FOCUS_MAX_REVIEW_ROUNDS',1) if self.s.flag('TASK_FOCUS_MODE') else self.s.integer('MAX_VALIDATION_ROUNDS',2)
        for iteration in range(rounds-1):
            if review.verdict=='SUPPORTED':break
            extra=[]
            for query in review.missing_queries[:self.s.integer('MAX_MISSING_QUERIES_PER_TASK',3)]:
                matches=search.search(query,embedding=False)
                if not matches:matches=search.search(query)
                matches=[m for m in matches if docs[m['source_id']].metadata.get('public')]
                self.store.event('additional_retrieval',{'task_id':task['task_id'],'query':query,'source_ids':[m['source_id'] for m in matches]})
                extra.extend(matches)
            known={(e['source_id'],e['location']) for e in excerpts}
            unique={m['chunk_id']:m for m in extra if (m['source_id'],m['location']) not in known}
            verification_error=any(v['issues'] for v in checks['fields'].values())
            if not unique and not verification_error:
                self.store.event('validation_stop',{'task_id':task['task_id'],'reason':'no_new_evidence'});break
            evidence=list(unique.values())
            repair_key=digest(json.dumps([task,review.model_dump(),evidence,checks],ensure_ascii=False,sort_keys=True))
            if repair_key in self.state.setdefault('validation_repairs',[]):break
            patch=self.ask('task_patch',{'task':task,'review':review.model_dump(),'additional_evidence':compact_evidence(evidence),
                'original_evidence':excerpts,'deterministic_checks':checks},TaskPatch)
            self.state['validation_repairs'].append(repair_key)
            changed=apply_patch(task,patch,self.store.documents())
            self.store.event('task_patch',{'task_id':task['task_id'],'round':iteration+1,'fields':changed,'reason':patch.reason})
            if not changed:break
            # Revalidate only after a real field change and include the additional original text.
            excerpts=citation_excerpts(task,docs)
            checks=next(c for c in validate_tasks(self.state['tasks'],self.store.documents()) if c['task_id']==task['task_id'])
            review=self.ask('evidence_validation',{'task':task,'original_evidence':excerpts,'deterministic_checks':checks},Review,role='validation')
            if (any(v['issues'] for v in checks['fields'].values()) or checks['metadata_issues']) and review.verdict=='SUPPORTED':review.verdict='PARTIAL'
            self.state['reviews'][task['task_id']]=review.model_dump()
            self.state['review_fingerprints'][task['task_id']]=digest(json.dumps([task,excerpts,checks,self.s.model('validation'),self.s.get('OPENAI_REASONING_EFFORT'),(Path(__file__).parent/'prompts/evidence_validation.md').read_text(encoding='utf-8')],ensure_ascii=False,sort_keys=True))
            self.state['evidence_validation']=validate_tasks(self.state['tasks'],self.store.documents())
            self.save()
        self.save()

    def cluster_signals(self,signals,contexts):
        # Never ask the model to repeat a growing list of hundreds of source IDs.
        # Each bounded response names local IDs; Python expands provenance losslessly.
        inputs={k:digest(json.dumps([v,contexts[k]],ensure_ascii=False,sort_keys=True)) for k,v in signals.items()}
        prior=self.state.get('task_clustering_inputs',{})
        if prior==inputs and self.state.get('task_groups'):return self.state['task_groups']
        unchanged={k for k,v in inputs.items() if prior.get(k)==v}
        nodes={};used=set();exclusions=[];pending=[]
        if prior:
            for group in self.state.get('task_groups',[]):
                ids=[k for k in group['signal_ids'] if k in unchanged]
                if not ids:continue
                identity='prior_'+digest('|'.join(sorted(ids)))[:20]
                nodes[identity]={'name':group['name'],'signal_ids':ids,'merge_reason':group['merge_reason'],
                    'contexts':[contexts[k] for k in ids][:20]};used.update(ids)
            for exclusion in self.state.get('task_signal_exclusions',[]):
                ids=[k for k in exclusion['signal_ids'] if k in unchanged]
                if ids:exclusions.append({**exclusion,'signal_ids':ids});used.update(ids)
        nodes.update({k:{'name':v['task_hint'],'signal_ids':[k],'signal':v,'context':contexts[k]} for k,v in signals.items() if k not in used})
        for level in range(self.s.integer('MAX_TASK_CLUSTERING_LEVELS',6)):
            output={};keys=clustering_order(nodes,level,self.state)
            for start in range(0,len(keys),20):
                batch={k:nodes[k] for k in keys[start:start+20]}
                compact=compact_signals({k:v['signal'] for k,v in batch.items() if 'signal' in v},force=True)
                payload={k:({'signal':compact[k],'context':v['context']} if 'signal' in v else
                    {'task_hint':v['name'],'merge_reason':v['merge_reason'],'contexts':v['contexts']}) for k,v in batch.items()}
                data={'existing_groups':[],'new_signals':payload,'hierarchy_level':level}
                messages=self.messages('task_clustering',data)
                fingerprint=digest(json.dumps([messages,TaskGroups.model_json_schema(),self.s.model('analysis'),
                    self.s.get('OPENAI_REASONING_EFFORT')],ensure_ascii=False,sort_keys=True))
                batches=self.state.setdefault('task_clustering_batches',{})
                previous=batches.get(fingerprint)
                if previous is not None:
                    result=TaskGroups.model_validate(previous['result'])
                else:
                    # Older interrupted runs sent full signals. Reuse those exact
                    # successful cached responses before sending compact inputs.
                    legacy={k:({'signal':v['signal'],'context':v['context']} if 'signal' in v else
                        {'task_hint':v['name'],'merge_reason':v['merge_reason'],'contexts':v['contexts']}) for k,v in batch.items()}
                    legacy_data={**data,'new_signals':legacy};cached=None
                    if hasattr(self.provider,'_structured_key') and self.s.flag('ENABLE_LLM_CACHE',True):
                        key=self.provider._structured_key(self.messages('task_clustering',legacy_data),TaskGroups,'analysis','task_clustering')
                        cached=self.store.cache_get(key)
                    if cached is not None:
                        result=TaskGroups.model_validate(cached)
                        self.store.event('clustering_cache_recovered',{'level':level,'batch_start':start,'input_keys':list(batch),'cache_key':key})
                    else:result=self.ask('task_clustering',data,TaskGroups)
                    batches[fingerprint]={'level':level,'input_keys':list(batch),'result':result.model_dump()}
                    self.save()
                assigned=set()
                for group in result.groups:
                    selected=[k for k in group.signal_ids if k in batch and k not in assigned]
                    if not selected:continue
                    assigned.update(selected)
                    expanded=sorted({sid for k in selected for sid in batch[k]['signal_ids']})
                    identity='group_'+digest('|'.join(expanded))[:20]
                    output[identity]={'name':group.name,'signal_ids':expanded,'merge_reason':group.merge_reason,
                        'contexts':[contexts[sid] for sid in expanded][:20]}
                for key in result.excluded_signal_ids:
                    if key not in batch or key in assigned:continue
                    assigned.add(key);exclusions.append({'signal_ids':batch[key]['signal_ids'],'reason':result.exclusion_reason,'level':level})
                for key in set(batch)-assigned:
                    pending.extend(batch[key]['signal_ids'])
                self.state['task_signal_exclusions']=exclusions;self.state['unassigned_task_signals']=sorted(set(pending))
                self.state['task_group_candidates']=[{k:v[k] for k in ('name','signal_ids','merge_reason')} for v in output.values()]
                self.save()
            if len(keys)<=20 or len(output)>=len(nodes) or not output:
                nodes=output;break
            nodes=output
        self.state['task_clustering_inputs']=inputs
        return [{k:v[k] for k in ('name','signal_ids','merge_reason')} for v in nodes.values()]


def apply_patch(task,patch,documents):
    """Accept cited changes to selected fields; keep unrelated fields intact."""
    import copy
    changed=[]
    list_fields={'related_internal_data_and_policies','main_activities','procedure','deliverables_and_results'}
    for change in patch.changes:
        if change.field not in list_fields and len(change.facts)!=1:continue
        candidate=copy.deepcopy(task)
        value=[f.model_dump() for f in change.facts]
        candidate[change.field]=value if change.field in list_fields else value[0]
        checks=validate_tasks([candidate],documents)[0]['fields'][change.field]
        if checks['issues'] or candidate[change.field]==task[change.field]:continue
        task[change.field]=candidate[change.field];changed.append(change.field)
    return changed
