import csv
import json
from collections import Counter, defaultdict
from .storage import atomic_json, now
from .schemas import TASK_FIELDS, TASK_LABELS, SourceDocument
from .security import source_key


def export_run(s,store,state):
    out=s.path('OUTPUT_DIR','./outputs')/store.run_id
    out.mkdir(parents=True,exist_ok=True)
    docs=store.documents()
    known={d.source_id for d in docs}
    pending=[SourceDocument(source_id=source_key(item['url']),url=item['url'],platform='unknown',
        title=item['url'],parent_id=source_key(item['parent']) if item.get('parent') else None,
        discovery_method=item.get('method','explicit_link'),access_status='DISCOVERED',processing_status='QUEUED')
        for item in state['queue'] if source_key(item['url']) not in known]
    from .requests_control import service_for
    for doc in pending:
        service=service_for(doc.url)
        doc.platform='notion' if service=='notion_public' else ('web' if service.startswith('web:') else service)
    inventory_docs=docs+pending
    meta={k:state.get(k) for k in ('run_id','root_url','created_at','updated_at','models','settings','effective_settings','status','limitations')}
    meta['exported_at']=now()
    meta['analysis_source_snapshot']=state.get('analysis_source_snapshot')
    meta['task_source_version_review']=state.get('task_source_version_review',{})
    meta['analysis_current_input_scope']=state.get('analysis_current_input_scope')
    meta['cached_synthesis_scope']=state.get('cached_synthesis_scope')
    meta['analysis_scope']=state.get('analysis_scope')
    meta['task_focus_scope']=state.get('task_focus_scope')
    def save(name,value):atomic_json(out/name,{'metadata':meta,'data':value})
    def md(name,body):
        (out/name).write_text(f'# {name}\n\nRun: {store.run_id}\nRoot: {state["root_url"]}\nStatus: {state["status"]}\n\n'+body,encoding='utf-8')
    inventory=[]
    for d in inventory_docs:
        value=d.model_dump(exclude={'raw_content','normalized_content','segments'})
        grant=state.get('grants',{}).get(d.source_id,{})
        value['discovery_observations']=grant.get('observations',[]);value['observed_view_ids']=grant.get('view_ids',[])
        inventory.append(value)
    save('source_inventory.json',inventory)
    with (out/'source_inventory.csv').open('w',encoding='utf-8-sig',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=['source_id','title','url','platform','parent_id','access_status','processing_status','analysis_status'])
        writer.writeheader();writer.writerows({k:d.get(k) for k in writer.fieldnames} for d in inventory)
    save('organization_profile.json',state.get('organization'))
    save('task_definitions.json',state['tasks'])
    save('standard_task_profiles.json',state.get('standard_task_profiles',{}))
    save('task_reorganization_log.json',state.get('task_reorganization_history',[]))
    from .task_drafts import build_task_drafts,draft_markdown
    drafts=build_task_drafts(docs,state)
    save('task_drafts.json',drafts)
    (out/'task_drafts.md').write_text(draft_markdown(drafts,docs),encoding='utf-8')
    by_dept=defaultdict(list)
    for task in state['tasks']:by_dept[task.get('department_name') or '미분류'].append(task)
    save('department_task_inventory.json',dict(by_dept))
    save('unresolved_references.json',[r for r in state['references'] if not r.get('excluded_from_current_scope') and r.get('evidence_status')!='RESOLVED'])
    from .graph import build_graph
    graph=build_graph(inventory_docs,state)
    save('knowledge_graph.json',graph)
    task_sources=[{c['source_id'] for field in TASK_FIELDS for fact in (t[field] if isinstance(t[field],list) else [t[field]]) for c in fact['evidence']} for t in state['tasks']]
    coverage={'discovered':len(inventory_docs),'fetched':sum(d.access_status=='FETCHED' for d in docs),
        'pending':len(state['queue']),'statuses':dict(Counter(d.processing_status for d in docs)),
        'analyzed_chunks':sum(a.get('chunks',0) for a in state.get('analysis_accounting',{}).values()),'historical_analysis_entries':len(state['analyses']),'semantic_chunks':len(state.get('semantic_done',[])),
        'full_collection_verified':False,'excluded_links':state.get('excluded_links',[]),
        'document_accounting':[{'source_id':d.source_id,'status':d.analysis_status,
            'work_signals':state.get('analysis_accounting',{}).get(d.source_id,{}).get('work_signals'),
            'task_links':sum(d.source_id in ids for ids in task_sources),
            'represented_by_identical_source':d.metadata.get('analysis_reuse',{}).get('source_id') if d.metadata.get('analysis_reuse',{}).get('complete') else None,
            'represented_task_links':sum(d.metadata.get('analysis_reuse',{}).get('source_id') in ids for ids in task_sources) if d.metadata.get('analysis_reuse',{}).get('complete') else 0} for d in docs]}
    content_counts=Counter(d.metadata.get('completeness',{}).get('status','COMPLETENESS_UNKNOWN') if d.access_status=='FETCHED' else ('METADATA_ONLY' if d.segments else 'BODY_NOT_COLLECTED') for d in inventory_docs)
    coverage['discovery']={'unique_resources':len(inventory_docs),'pending_resources':len(state['queue']),
        'processing_ratio_of_known_resources':sum(d.access_status=='FETCHED' for d in docs)/max(1,len(inventory_docs)),
        'whole_company_total_known':False,'unresolved_references':sum(r.get('evidence_status')!='RESOLVED' for r in state['references'])}
    coverage['content']={'statuses':dict(content_counts),'database_scopes':[{'source_id':d.source_id,'title':d.title,
        'record_ids_observed':d.metadata.get('record_count',0),'completeness':d.metadata.get('completeness',{})} for d in docs if d.document_type=='database'],
        'sheet_scopes':[{'source_id':d.source_id,'tabs':d.metadata.get('tabs'),'validation':d.metadata.get('workbook_validation')} for d in docs if d.platform=='google_sheets'],
        'calendar_periods':[d.metadata for d in docs if d.platform=='google_calendar']}
    coverage['analysis']={'documents_by_status':dict(Counter(d.analysis_status for d in inventory_docs)),
        'tasks_by_department':{dept:len(ts) for dept,ts in by_dept.items()},'eight_field_tasks':sum(all(f in t for f in TASK_FIELDS) for t in state['tasks']),
        'unclassified_tasks':sum(not t.get('department_name') for t in state['tasks']),
        'review_verdicts':dict(Counter(r['verdict'] for r in state['reviews'].values())),
        'unlinked_analyzed_documents':[a for a in coverage['document_accounting'] if a['status']=='ANALYZED' and not a['task_links'] and not a['represented_task_links']],
        'potential_missing_work_sources':[a for a in coverage['document_accounting'] if a['status']=='ANALYZED' and a['work_signals'] and not a['task_links'] and not a['represented_task_links']],
        'task_inventory_review':state.get('task_inventory_review')}
    coverage['analysis']['excluded_task_signals']=state.get('task_signal_exclusions',[])
    snapshot=state.get('analysis_source_snapshot')
    coverage['analysis']['source_snapshot']=snapshot
    coverage['analysis']['cached_synthesis_scope']=state.get('cached_synthesis_scope')
    coverage['analysis']['root_depth_scope']=state.get('analysis_scope')
    coverage['analysis']['out_of_scope_reference_count']=sum(bool(r.get('excluded_from_current_scope')) for r in state['references'])
    coverage['analysis']['portfolio_refinement']=state.get('task_portfolio_refinement')
    coverage['analysis']['exact_text_reuse']=[{'source_id':d.source_id,**d.metadata['analysis_reuse']} for d in docs if d.metadata.get('analysis_reuse')]
    coverage['analysis']['sources_outside_snapshot']=[d.source_id for d in inventory_docs
        if snapshot and snapshot.get('source_versions',{}).get(d.source_id)!=d.content_hash]
    coverage['analysis']['unassigned_task_signals']=state.get('unassigned_task_signals',[])
    from .storage import digest
    defined={t['task_id'] for t in state['tasks']}
    candidate_reviews=state.get('task_candidate_reviews',{})
    coverage['analysis']['task_candidate_reviews']=candidate_reviews
    coverage['analysis']['unverified_zero_call_drafts']=len(drafts)
    coverage['analysis']['task_groups_pending_definition']=[g['name'] for g in state.get('task_groups',[])
        if 'task_'+digest('|'.join(sorted(g['signal_ids'])))[:16] not in defined
        and candidate_reviews.get('task_'+digest('|'.join(sorted(g['signal_ids'])))[:16],{}).get('decision','DEFINE')=='DEFINE']
    save('coverage_report.json',coverage)
    save('api_usage_report.json',{'summary':state.get('usage',{}),'calls':store.events('api_usage'),'attempts':store.events('api_attempt'),
        'errors':store.events('api_error'),'structured_errors':store.events('structured_error'),
        'exact_text_reuse':store.events('exact_analysis_reuse'),'recovered_clustering_batches':store.events('clustering_cache_recovered'),
        'pricing_note':'Conservative local estimate from configured official pricing including default cache writes. Missing historical write breakdown is upper-bounded at the default 30m write rate; cached reads use the higher ordinary input rate. Failed-call reservations retained. Not provider billing.'})
    for filename,events in [('execution_log.jsonl',store.events()),('semantic_discovery_log.jsonl',store.events('semantic_tool'))]:
        (out/filename).write_text(''.join(json.dumps(e,ensure_ascii=False)+'\n' for e in events),encoding='utf-8')
    md('discovery_report.md','\n'.join(f'- [{d.title}]({d.url}): {d.access_status} / {d.processing_status}; {len(d.segments)} segments' for d in inventory_docs)+'\n\n## Constraints\n'+ '\n'.join('- '+x for x in state['limitations']))
    md('organization_profile.md',json.dumps(state.get('organization'),ensure_ascii=False,indent=2) if state.get('organization') else 'AI 조직 분석 미실행 또는 차단됨. 조직을 임의 생성하지 않았습니다.')
    task_md=[]
    for t in state['tasks']:
        task_md.append(f'## {t["task_name"]["value"]}\n\n부서: {t.get("department_name") or "미분류"} · 상태: {t["operational_status"]}\n')
        review=state.get('reviews',{}).get(t['task_id'])
        task_md.append(f'독립 검토: {review["verdict"] if review else "PENDING"}. 근거 부족·추론은 검토 보고서를 함께 확인하세요.\n')
        for i,(field,label) in enumerate(zip(TASK_FIELDS,TASK_LABELS),1):
            task_md.append(f'### {i}. {label}\n')
            facts=t[field] if isinstance(t[field],list) else [t[field]]
            if not facts:task_md.append('확인 불가 / 자료 부족\n')
            for fact in facts:
                task_md.append(f'{fact["value"]} ({fact["status"]})\n')
                for c in fact['evidence']:
                    d=next((x for x in docs if x.source_id==c['source_id']),None)
                    kind='Python 집계' if c['location'].startswith('computed:') else '원문'
                    task_md.append(f'> {c["quote"]}\n\n{kind} 근거: [{c["location"]}]({d.url if d else ""})\n')
    md('task_definitions.md','\n'.join(task_md) or '업무 정의서가 아직 생성되지 않았습니다.')
    md('department_task_inventory.md','\n'.join(f'## {d}\n\n'+ '\n'.join('- '+t['task_name']['value'] for t in ts) for d,ts in by_dept.items()) or '발견 업무 없음 / 분석 미완료')
    md('company_wiki.md','[조직 분석](organization_profile.md) · [부서별 업무](department_task_inventory.md) · [업무 정의](task_definitions.md)\n\n'+ '\n'.join(f'- [{d.title}]({d.url})' for d in docs))
    md('validation_report.md',json.dumps({'citations':state.get('evidence_validation',[]),'reviews':state.get('reviews',{}),
        'collection_failures':[{'url':d.url,'error':d.metadata.get('error')} for d in docs if d.access_status!='FETCHED'],
        'unresolved_references':sum(r.get('evidence_status')!='RESOLVED' for r in state['references']),
        'task_inventory_review':state.get('task_inventory_review'),'limitations':state['limitations']},ensure_ascii=False,indent=2))
    atomic_json(out/'run.json',state)
    from .requests_control import RequestController
    controller=RequestController(s,store)
    save('request_diagnostics.json',{'services':controller.snapshot(),'browser_metrics':store.events('browser_metrics')})
    from .connector_status import connector_status
    save('connector_status.json',connector_status(s,store,controller))
