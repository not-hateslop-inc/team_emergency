"""Stored-data operating decisions, actual bounded work execution and a single final company report."""
import csv
import io
import json
import re
import time
from collections import Counter,defaultdict
from pathlib import Path
from .repository import signature,encoded
from .snapshots import sync,citations
from .workflow import save_spec,execute,implementation_version,mask
from .schemas import Prototype
from knowledge_engine.storage import now


def policy():
    result=json.loads((Path(__file__).resolve().parents[2]/'config/operational_assessment.json').read_text(encoding='utf-8'))
    if sum(result['weights'].values())!=100 or any(v<0 for v in result['weights'].values()):raise ValueError('Operating assessment weights must total 100')
    if not 0<=result['threshold']<=100:raise ValueError('Invalid operating decision threshold')
    return result


def analysis_version():return signature(Path(__file__).read_text(encoding='utf-8'))


def fact_text(value):
    if isinstance(value,dict):return str(value.get('value',''))
    if isinstance(value,list):return ' '.join(fact_text(v) for v in value)
    return ''


def company_documents(repo,workspace):
    docs={}
    for row in repo.db.execute('SELECT value FROM sources WHERE run=?',(workspace,)):
        d=json.loads(row[0])
        if d.get('access_status')!='FETCHED' or d.get('platform')=='image' or d.get('analysis_status') in (
            'EXCLUDED_IRRELEVANT','EXCLUDED_EXTERNAL_REFERENCE','EXCLUDED_DUPLICATE'):continue
        docs[d['source_id']]=d
    return docs


def related_sources(snapshot,documents):
    p=snapshot['payload'];task=p['task'];ids=set(p['source_versions'])&set(documents)
    # Resolve internal identifiers in saved text without creating URLs or making network requests.
    text=' '.join(fact_text(task.get(k)) for k in ('main_activities','procedure','related_internal_data_and_policies'))
    identifiers=set(re.findall(r'\b(?:EDU|OPS|SEC|EVT)-[A-Za-z0-9_-]+',text))
    for sid,d in documents.items():
        if any(i in d.get('normalized_content','') for i in identifiers):ids.add(sid)
    urls={url for sid in list(ids) for url in documents[sid].get('outgoing_links',[])}
    ids.update(sid for sid,d in documents.items() if d.get('url') in urls)
    return ids


def capability_sources(key,related,documents):
    selected=[]
    for sid,d in documents.items():
        title=d.get('title','');platform=d.get('platform')
        if key=='finance':ok=platform=='google_sheets' and any(re.search(r'예산|거래|정산|지급|회계',str(t)) for t in d.get('metadata',{}).get('tabs',[]))
        elif key=='calendar':ok=platform=='google_calendar'
        elif key=='code':ok=platform=='github'
        elif key=='library':ok=sid in related or bool(re.search(r'교육|실습|자료실|EDU-',title))
        else:ok=sid in related
        if ok:selected.append(sid)
    # Exact duplicate source bodies remain stored but are processed once per bounded work item.
    seen=set();result=[]
    for sid in sorted(selected,key=lambda i:(i not in related,i)):
        d=documents[sid];key_hash=d.get('content_hash') or sid
        if key_hash in seen:continue
        seen.add(key_hash);result.append(sid)
    if key in ('handover','feedback','brief'):
        pattern={'handover':r'인수인계|후속|미완료|담당|조치|기한|마감|넘겨|전달',
            'feedback':r'피드백|회고|개선|불편|문제|의견|아쉬|잘된|설문',
            'brief':r'일정|일시|장소|대상|모집|행사|교육|신청|공지|참여'}[key]
        result=[sid for sid in result if any(re.search(pattern,s['text']) for s in documents[sid].get('segments',[]))]
    return result


def component(score,reason,source_ids=(),upper=None,basis='DERIVED'):
    return {'score':score,'lower':score,'upper':score if upper is None else upper,'reason':reason,
        'source_ids':sorted(source_ids),'basis':basis}


def score_components(components,settings):
    return {'lower':round(sum(settings['weights'][k]*v['lower']/5 for k,v in components.items()),2),
        'upper':round(sum(settings['weights'][k]*v['upper']/5 for k,v in components.items()),2),
        'evidence_coverage':sum(settings['weights'][k] for k,v in components.items() if v['upper']==v['lower'])/100}


def evaluate_task(repo,snapshot,documents,settings=None):
    settings=settings or policy();p=snapshot['payload'];task=p['task'];related=related_sources(snapshot,documents)
    activities=[];targets={};all_ids=p['activity_ids']
    for identity in p['activity_records']:
        original=repo.get(identity)['payload'];signal=original.get('signal') or {}
        text=' '.join(fact_text(signal.get(k)) for k in ('activity','trigger','procedure','outputs'))
        evidence=[c for c in citations(signal.get('activity')) if c['source_id'] in documents and
            any(s['location']==c['location'] and c['quote'] in s['text'] for s in documents[c['source_id']].get('segments',[]))]
        supported=[]
        for key,cap in settings['capabilities'].items():
            if not evidence or not re.search(cap['pattern'],text,re.I):continue
            sources=capability_sources(key,related|{c['source_id'] for c in evidence},documents)
            if not sources:continue
            supported.append(key)
            target=targets.setdefault(key,{'capability':key,'activity_ids':[],'source_ids':sources,'label':cap['label'],
                'output':cap['output'],'human_remaining':cap['human']})
            target['activity_ids'].append(original['activity_id'])
        # The narrow tool contract has known procedure/validation; economic gain is not invented.
        parts={
            'access':component(5 if evidence else 0,'활동의 원문 인용과 저장 자료를 대조함' if evidence else '활동 원문을 입증하지 못해 현재 적용 대상에서 제외', [c['source_id'] for c in evidence]),
            'digital':component(5 if supported else 2,'선정 도구는 저장된 문서·표·코드만 처리' if supported else '자료 열람은 가능하나 실제 활동의 디지털 수행을 입증하지 못함'),
            'procedure':component(5 if supported else 2,'검토된 함수의 입력→처리→출력 절차로 실행' if supported else '기존 업무 절차를 사람이 수행'),
            'criteria':component(4 if supported else 0,'정확 일치·열 합계·출처 위치·패턴 등 범위를 한정한 규칙' if supported else '실행 가능한 판단 규칙을 확보하지 못함',upper=None if supported else 5),
            'technology':component(5 if supported else 0,'현재 설치된 읽기 전용 도구에 대응' if supported else '현재 도구가 이 활동의 실행 기능을 제공하지 않음'),
            'validation':component(4 if supported else 0,'원문 식별자·출력 구조·수치/구절을 별도 검사. 의미 판단은 사람에게 유지' if supported else '현재 도구 결과의 수용 기준을 입증하지 못함',upper=None if supported else 5),
            'risk_control':component(5 if supported else 1,'원본 변경·게시·지급·승인 없이 결과물을 생성' if supported else '실제 활동의 책임과 승인을 사람이 유지'),
            'economics':component(0,'인간 노동시간·단가를 만들어 넣지 않음. 실제 실행비용과 작업량은 비교에서 별도로 계측',upper=5)
        }
        scores=score_components(parts,settings);passed=bool(supported) and scores['lower']>=settings['threshold']
        activities.append({'activity_id':original['activity_id'],'activity':fact_text(signal.get('activity')) or '원문 연결을 입증하지 못한 기존 활동',
            'decision':'O' if passed else 'X','detail':'O_ASSISTED' if passed else 'X_EVIDENCE','score':scores['lower'],
            'score_range':[scores['lower'],scores['upper']],'capabilities':supported if passed else [],
            'scope':'명시된 일부 보조 처리만 허용. 원래 활동 전체 완료를 뜻하지 않음' if passed else '현재 실행 방식은 인간 수행으로 확정',
            'evidence':evidence,'components':parts})
    valid_ids={a['activity_id'] for a in activities if a['decision']=='O'}
    for key in list(targets):
        targets[key]['activity_ids']=[i for i in targets[key]['activity_ids'] if i in valid_ids]
        if not targets[key]['activity_ids']:targets.pop(key)
    evidence_source_ids=sorted(related)
    physical=bool(re.search(r'현장|장비.*반납|장소.*예약|리허설|행사.*운영|교육.*운영',task['task_name']['value']))
    purpose=task['definition_and_purpose']['value']
    # Existing tools produce checks/drafts, while existing tasks retain execution, approval and purpose.
    whole={
        'access':component(4 if related else 0,f'업무 근거로 연결된 저장 자료 {len(related)}개',related),
        'digital':component(2 if physical else 4,'현장·물리적 수행이 포함됨' if physical else '문서 작업 기반이며 책임 있는 판단은 남음'),
        'procedure':component(min(4,len(task.get('procedure',[]))),f"기존 수행 절차 {len(task.get('procedure',[]))}개를 검토함"),
        'criteria':component(2 if p['profile'].get('decision_criteria',{}).get('status')=='FACT' else 0,'명시된 기준 범위만 인정하며 판단 기준의 완결성을 추정하지 않음',upper=5),
        'technology':component(3 if targets else 0,f'현재 실행 가능한 보조 기능 {len(targets)}종. 업무 전체를 수행하는 도구는 아님'),
        'validation':component(2 if targets else 0,'보조 결과물 검사는 가능하나 전체 업무 결과와 실제 이행의 검증을 대체하지 않음',upper=5),
        'risk_control':component(2,'승인·실제 수행·사내 책임은 사람에게 유지'),
        'economics':component(0,'동일 작업량의 인간 실측·단가 기록이 없어 전체 경제성 확보로 판정하지 않음',upper=5)
    }
    scores=score_components(whole,settings)
    reason=('저장 자료의 보조 작업은 실행할 수 있지만 ' if targets else '현재 도구로 수행이 입증된 보조 작업이 없고 ')+('현장 수행과 ' if physical else '')+'업무 목적 달성·최종 판단·승인을 사람이 맡아야 하므로 업무 전체는 X로 확정합니다.'
    return {'task_id':task['task_id'],'task_version':p['task_version'],'task_name':task['task_name']['value'],
        'department':task.get('department_name') or '공통 업무','score':scores['lower'],'score_range':[scores['lower'],scores['upper']],
        'evidence_coverage':scores['evidence_coverage'],'decision':'X','decision_detail':'X_PHYSICAL' if physical else 'X_HUMAN_JUDGMENT' if targets else 'X_TECHNICAL',
        'partial_decision':'O' if targets else 'X','reason':reason,'purpose':purpose,'components':whole,'activities':activities,
        'prototype_targets':list(targets.values()),'automatable_activity_ids':sorted(valid_ids),
        'human_required_activity_ids':all_ids,'human_remaining':[t['human_remaining'] for t in targets.values()] or [purpose],
        'human_scope_note':'보조 도구는 활동의 일부만 처리하므로 원래 활동의 담당 책임은 사람에게 남음',
        'evidence_source_ids':evidence_source_ids,'policy_version':settings['version'],
        'basis':'DERIVED','confidence':'저장 자료와 현 구현 범위에 대한 운영 판단. 업무 대체 성능의 통계적 인증이 아님',
        'hard_gates':{'input_available':bool(related),'whole_task_executable':False,'bounded_output_defined':bool(targets),
            'bounded_output_verifiable':bool(targets),'human_approval_preserved':True}}


def batch_sources(ids,documents):
    batch=[];size=0
    for sid in ids:
        d=documents[sid];size_hint=len(encoded(d.get('segments',[])).encode())+len(d.get('normalized_content','').encode())
        if batch and (len(batch)>=40 or size+size_hint>1800000):yield batch;batch=[];size=0
        if size_hint>2500000:continue
        batch.append(sid);size+=size_hint
    if batch:yield batch


def verify_output(capability,output,documents,source_ids):
    errors=[];checks=[]
    if capability=='library':
        rows=output.get('inventory',[]);checks.append('자료 목록과 입력 자료 수 일치')
        if {r['source_id'] for r in rows}!=set(source_ids):errors.append('자료 목록 누락 또는 범위 초과')
    elif capability=='finance':
        checks.append('저장된 테이블을 대상으로 검증표 생성')
        if not output.get('tables'):errors.append('검증 테이블 없음')
        from decimal import Decimal
        from knowledge_engine.sheet_stats import tables_in
        for table in output.get('tables',[]):
            d=documents.get(table['source_id'])
            if not d or table['source_id'] not in source_ids:errors.append('입력 밖의 재무 출처');continue
            values=json.loads(d.get('raw_content','{}')).get('values',{})
            matches=[item for item in tables_in(values.get(table['tab'],[])) if item[0]==table['header_raw_row']]
            if not matches:errors.append('원본 테이블 위치 불일치');continue
            _,headers,body,_=matches[0]
            if len(body)!=table['data_rows']:errors.append('원본 데이터 행 수 불일치')
            for label,reported in table['column_sums'].items():
                if label not in headers:errors.append('존재하지 않는 열');continue
                index=headers.index(label)
                numbers=[Decimal(str(row[index])) for _,row in body if index<len(row) and isinstance(row[index],(int,float)) and not isinstance(row[index],bool)]
                if sum(numbers)!=Decimal(reported):errors.append('독립 재계산한 열 합계와 다름')
    elif capability=='calendar':
        checks.append('일정 식별자·시작 시각 중복 제거와 집계 일치')
        if output.get('event_count')!=len(output.get('events',[])):errors.append('일정 집계 불일치')
        expected=set()
        for sid in source_ids:
            for segment in documents[sid].get('segments',[]):
                try:event=json.loads(segment['text'])
                except (ValueError,TypeError):continue
                if isinstance(event,dict):expected.add((event.get('uid'),event.get('start')))
        if {(e['uid'],e['start']) for e in output.get('events',[])}!=expected:errors.append('원본 일정 누락 또는 추가')
    elif capability=='code':
        checks.append('저장 파일 수·의심 위치 출력. 비밀 문자열은 출력하지 않음')
        if output.get('file_count')!=len(output.get('files',[])):errors.append('파일 집계 불일치')
        if {f['source_id'] for f in output.get('files',[])}!={sid for sid in source_ids if documents[sid]['platform']=='github'}:errors.append('저장 파일 누락')
    else:
        checks.append('각 구절이 선택한 원문의 해당 위치에 존재')
        for row in output.get('records',[]):
            d=documents.get(row['source_id'])
            if not d or row['source_id'] not in source_ids or not any(s['location']==row['location'] and row['quote'] in s['text'] for s in d.get('segments',[])):
                errors.append('원문 구절/출처 불일치')
        if not output.get('records'):errors.append('근거 구절 없음')
    return {'passed':not errors,'checks':checks,'errors':errors,'scope':'정해진 규칙과 원문 정합성 검사. 최종 의미 판단은 사람 검토'}


def run_target(repo,snapshot,assessment_record,target,documents,force=False,request_scope=None):
    settings=policy();cap=settings['capabilities'][target['capability']];spec=Prototype(template='operational:'+target['capability'],
        objective=cap['label']+' — '+snapshot['payload']['task']['task_name']['value'],activity_ids=target['activity_ids'],
        workflow_steps=[{'step_id':'work','tool':cap['tool'],'execution_type':'DETERMINISTIC_CODE',
            'arguments':{'kind':target['capability']} if cap['tool']=='records_review' else {}}],
        input_schema={'type':'object','required':['source_ids'],'properties':{'source_ids':{'type':'array','items':{'type':'string'}}}},
        output_schema={'type':'object','required':['work']},required_tools=[cap['tool']],source_scope='stored_company',
        known_limitations=[cap['human'],'보조 범위에 한정. 원본 변경과 외부 게시 없음'],timeout_seconds=45)
    prototype=save_spec(repo,snapshot['id'],spec.model_dump())
    results=[]
    for ids in batch_sources(target['source_ids'],documents):
        inputs={'source_ids':ids};versions={i:documents[i].get('content_hash') for i in ids}
        import uuid
        request='operating-'+signature([prototype['id'],versions,settings['version']])[:24]+('-'+uuid.uuid4().hex[:8] if force else '')
        if request_scope:request+='-review-'+signature(request_scope)[:16]
        result=execute(repo,prototype['id'],inputs,request)
        output=result['payload']['step_results'].get('work',{})
        # Compare unmasked originals to masked output only for shape; exact quote validation before display uses originals.
        check=verify_output(target['capability'],output,documents,ids)
        if check['errors'] and target['capability'] in ('handover','feedback','brief'):
            masked_docs={i:mask(documents[i],repo.settings) for i in ids}
            check=verify_output(target['capability'],output,masked_docs,ids)
        review=repo.put('quality_reviews',snapshot['workspace'],check,snapshot_id=snapshot['id'],parent_id=result['id'],
            links=[(assessment_record['id'],'operating_assessment')])
        results.append({'execution_id':result['id'],'prototype_id':prototype['id'],'validation_id':review['id'],
            'source_ids':ids,'capability':target['capability'],'label':target['label'],'output_type':target['output'],
            'status':result['status'],'validated':check['passed'] and result['status']=='SUCCEEDED',
            'seconds':result['payload']['wall_elapsed_seconds'],'tool_seconds':sum(v.get('seconds',0) for v in result['payload']['step_log']),
            'api_cost_usd':result['payload']['api_cost_usd'],'human_remaining':target['human_remaining'],
            'error':result['payload'].get('error'),'validation_errors':check['errors']})
    return results


def human_workload(snapshot,assessment,documents):
    ids=assessment['evidence_source_ids'];docs=[documents[i] for i in ids];sheet_rows=0;sheet_cells=0
    for d in docs:
        if d['platform']=='google_sheets':
            try:values=json.loads(d['raw_content']).get('values',{})
            except (ValueError,TypeError):values={}
            sheet_rows+=sum(len(v) for v in values.values());sheet_cells+=sum(sum(len(row) for row in v) for v in values.values())
    time_evidence=[]
    # Never reinterpret event duration, deadline, or meeting length as human labor.
    for d in docs:
        for segment in d.get('segments',[]):
            if re.search(r'(?:실제\s*)?(?:처리|작업|투입|검토)\s*(?:소요\s*)?시간\s*[:：]\s*\d+(?:\.\d+)?\s*(?:분|시간|초)',segment['text']):
                time_evidence.append({'source_id':d['source_id'],'location':segment['location'],'quote':segment['text'][:1000]})
    task=snapshot['payload']['task']
    return {'source_count':len(docs),'text_characters':sum(len(d.get('normalized_content','')) for d in docs),
        'recorded_rows_including_headers':sheet_rows,'recorded_cells_including_headers':sheet_cells,
        'activity_count':len(snapshot['payload']['activity_ids']),'procedure_steps':len(task.get('procedure',[])),
        'roles':task.get('owner_roles',[]),'procedures':[f['value'] for f in task.get('procedure',[])],
        'approval_roles':[f['value'] for f in task.get('approval_roles',[])],
        'time_record_candidates':time_evidence,'labor_seconds':None,
        'labor_basis':'처리량·절차는 원문에서 도출. 기록된 문맥이 동일 작업량의 실제 노동시간임을 입증한 값만 시간 비교에 사용',
        'basis':'DERIVED','source_ids':ids}


def compare_task(repo,snapshot,assessment_record,executions,documents):
    a=assessment_record['payload'];human=human_workload(snapshot,a,documents);successful=[e for e in executions if e['validated']]
    processed=set(i for e in successful for i in e['source_ids'])
    modes='PARTIAL_AUTOMATION' if successful else 'HUMAN_ONLY'
    return repo.put('operational_comparisons',snapshot['workspace'],{'task_id':a['task_id'],'task_version':a['task_version'],
        'task_name':a['task_name'],'department':a['department'],'assessment_id':assessment_record['id'],
        'human_analysis':human,'executions':executions,'execution_ids':[e['execution_id'] for e in executions],
        'processed_source_count':len(processed),'matched_human_source_count':len(processed),
        'comparison_scope':'기존 방식에서 같은 자료를 처리해야 하는 작업량과 실제 보조 도구 실행을 비교. 인간 시간을 실측한 실험은 아님',
        'ai_seconds':sum(e['seconds'] for e in executions) if executions else None,
        'api_cost_usd':sum(e['api_cost_usd'] for e in executions),
        'validated_executions':len(successful),'attempted_executions':len(executions),
        'final_mode':modes,'final_reason':'원문 정합성 검사를 통과한 보조 결과물을 사용하고 최종 수행·승인은 사람이 유지' if successful else
            '현재 실행·검증된 처리 범위가 없어 기존 인간 수행 방식으로 확정',
        'human_remaining':a['human_remaining'],'labor_saving_percent':None,'cost_saving_percent':None,
        'excluded_metrics':{'human_time':'동일 작업량의 실제 노동시간으로 입증한 기록이 없어 시간 절감률 계산에서 제외',
            'labor_cost':'역할별 단가·잔존 노동시간이 없어 인건비 절감 계산에서 제외','fte':'연간 빈도와 실제 노동시간의 연결 기록이 없어 인력 환산에서 제외'},
        'time_vs_labor_note':'빠른 도구 실행시간을 인간 노동시간 절감률로 바꾸지 않음','basis':'DERIVED_AND_MEASURED'},
        status='COMPLETE',snapshot_id=snapshot['id'],parent_id=assessment_record['id'],
        links=[(e['execution_id'],'actual_work') for e in executions])


def current_report(repo,workspace):
    rows=repo.list(workspace,'transformation_reports',1)
    return rows[0] if rows else None


def reusable_results(repo,workspace,snapshots,documents,settings):
    previous=current_report(repo,workspace)
    if not previous or previous['status']!='COMPLETE':return None
    p=previous['payload']
    if (p.get('implementation_version')!=implementation_version() or p.get('analysis_version')!=analysis_version()
        or p.get('policy_hash')!=signature(settings)
        or p.get('source_versions')!={i:d.get('content_hash') for i,d in documents.items()}
        or p.get('source_count')!=repo.db.execute('SELECT count(*) FROM sources WHERE run=?',(workspace,)).fetchone()[0]):return None
    expected={s['payload']['task']['task_id']:s['id'] for s in snapshots}
    try:
        assessments={r['payload']['task_id']:r for r in assessment_rows(repo,previous)}
        comparisons={r['payload']['task_id']:r for r in comparison_rows(repo,previous)}
        if set(assessments)!=set(expected) or set(comparisons)!=set(expected):return None
        for tid,sid in expected.items():
            a,c=assessments[tid],comparisons[tid]
            if (a['status']!='COMPLETE' or c['status']!='COMPLETE' or a['snapshot_id']!=sid or c['snapshot_id']!=sid
                or c['payload']['assessment_id']!=a['id']):return None
            for e in c['payload']['executions']:
                if not e['validated'] or repo.get(e['execution_id'])['status']!='SUCCEEDED':return None
    except (ValueError,KeyError):return None
    return previous,assessments,comparisons


def complete_company(repo,workspace,progress=None,force=False,force_task_ids=None):
    from knowledge_engine.run_lock import RunLock
    lock=RunLock(repo.settings.path('DATA_DIR','./data')/'locks'/('operational_company_'+workspace+'.lock')).acquire()
    try:return _complete_company(repo,workspace,progress,force,force_task_ids)
    finally:lock.release()


def _complete_company(repo,workspace,progress=None,force=False,force_task_ids=None):
    start=time.monotonic();settings=policy();snapshots=sync(repo,workspace);documents=company_documents(repo,workspace)
    forced=set(force_task_ids or ())
    if forced-{s['payload']['task']['task_id'] for s in snapshots}:raise ValueError('Unknown selected task')
    reusable=None if force else reusable_results(repo,workspace,snapshots,documents,settings)
    if reusable and not forced:
        if progress:progress(len(snapshots),len(snapshots),'변경 없는 저장 결과 확인 완료')
        return reusable[0]
    assessments=[];comparisons=[];all_executions=[];activities=0
    for index,snapshot in enumerate(snapshots):
        if progress:progress(index,len(snapshots),snapshot['payload']['task']['task_name']['value'])
        tid=snapshot['payload']['task']['task_id']
        if reusable and tid not in forced:
            record=reusable[1][tid];comparison=reusable[2][tid]
            assessments.append(record);comparisons.append(comparison)
            activities+=len(record['payload']['activities']);all_executions.extend(comparison['payload']['executions'])
            continue
        assessment=evaluate_task(repo,snapshot,documents,settings);activities+=len(assessment['activities'])
        record=repo.put('operational_assessments',workspace,assessment,status='COMPLETE',snapshot_id=snapshot['id'],
            key=[snapshot['id'],assessment,implementation_version(),analysis_version()])
        executions=[]
        for target in assessment['prototype_targets']:
            try:executions.extend(run_target(repo,snapshot,record,target,documents,force or assessment['task_id'] in (force_task_ids or set())))
            except (ValueError,RuntimeError,PermissionError,OSError) as exc:
                executions.append({'capability':target['capability'],'label':target['label'],'source_ids':target['source_ids'],
                    'execution_id':None,'status':'FAILED','validated':False,'seconds':0,'api_cost_usd':0,
                    'human_remaining':target['human_remaining'],'error':repo.settings.redact(str(exc))})
        # Preserve failures, but link only actual existing execution records.
        comparison=compare_task(repo,snapshot,record,[e for e in executions if e['execution_id']],documents)
        if any(not e['execution_id'] for e in executions):
            comparison=repo.put('operational_comparisons',workspace,{**comparison['payload'],'setup_failures':[e for e in executions if not e['execution_id']]},
                status='COMPLETE_WITH_FALLBACK',snapshot_id=snapshot['id'],parent_id=record['id'])
        assessments.append(record);comparisons.append(comparison);all_executions.extend(executions)
    expected={s['payload']['task']['task_id'] for s in snapshots}
    if {a['payload']['task_id'] for a in assessments}!=expected or {c['payload']['task_id'] for c in comparisons}!=expected:
        raise RuntimeError('Result coverage mismatch')
    good=[e for e in all_executions if e['validated']]
    source_total=repo.db.execute('SELECT count(*) FROM sources WHERE run=?',(workspace,)).fetchone()[0]
    report={'generated_at':now(),'workspace':workspace,'root_url':repo.legacy(workspace).get('root_url'),
        'scope':'현재 저장된 유효 회사 자료와 활성 업무. 새 수집·전체 업무 재정의·외부 수치 대입 없음',
        'policy_version':settings['version'],'policy_hash':signature(settings),'implementation_version':implementation_version(),
        'analysis_version':analysis_version(),
        'source_versions':{i:d.get('content_hash') for i,d in documents.items()},
        'source_count':source_total,'valid_source_count':len(documents),'task_count':len(snapshots),'activity_count':activities,
        'assessment_ids':[r['id'] for r in assessments],'comparison_ids':[r['id'] for r in comparisons],
        'decisions':dict(Counter(r['payload']['decision'] for r in assessments)),
        'partial_o_tasks':sum(r['payload']['partial_decision']=='O' for r in assessments),
        'modes':dict(Counter(r['payload']['final_mode'] for r in comparisons)),
        'execution_count':len({e['execution_id'] for e in all_executions if e['execution_id']}),
        'validated_execution_count':len({e['execution_id'] for e in good}),
        'executed_task_count':sum(bool(r['payload']['executions']) for r in comparisons),
        'actual_processed_sources':len({i for e in good for i in e['source_ids']}),
        'tool_types':sorted({e['capability'] for e in good}),'api_cost_usd':sum(e['api_cost_usd'] for e in all_executions),
        'missing_results':{'assessment':0,'decision':0,'human_process':0,'final_mode':0,'report_task':0},
        'annual_labor_saving':None,'fte_saving':None,'cash_saving':None,
        'financial_scope':'실제 노동시간·단가·연간 빈도를 연결해 계산할 수 있는 업무 0개. 인력·금액을 전체 회사 효과로 확대하지 않음',
        'recommendation':'실행·검증한 자료 처리에만 보조 도구를 적용하고 업무 목적 달성·현장 수행·판단·승인은 기존 담당자에게 유지',
        'runtime_seconds':time.monotonic()-start,'paid_calls':0,'source_collection_calls':0,
        'note':'규칙 기반 처리와 원문 편집으로 생성한 결과. 새 LLM 추론 또는 전체 업무 자동화 성능 검증으로 표시하지 않음'}
    fingerprint=signature({k:v for k,v in report.items() if k not in ('generated_at','runtime_seconds')})
    result=repo.put('transformation_reports',workspace,report,status='COMPLETE',key=fingerprint,
        links=[(r['id'],'assessment') for r in assessments]+[(r['id'],'comparison') for r in comparisons])
    if progress:progress(len(snapshots),len(snapshots),'전체 결과 저장 완료')
    return result


def assessment_rows(repo,report):
    return [repo.get(i) for i in report['payload']['assessment_ids']]


def comparison_rows(repo,report):return [repo.get(i) for i in report['payload']['comparison_ids']]


def export_report(repo,report,format='markdown'):
    p=report['payload'];assessments=assessment_rows(repo,report);comparisons={r['payload']['task_id']:r['payload'] for r in comparison_rows(repo,report)}
    rows=[]
    names={'PARTIAL_AUTOMATION':'일부 활동 자동화','HUMAN_ONLY':'사람 수행 유지'}
    for record in assessments:
        a=record['payload'];c=comparisons[a['task_id']]
        rows.append({'부서':a['department'],'업무명':a['task_name'],'보수적 점수':a['score'],'업무 전체':a['decision'],
            '일부 활동':a['partial_decision'],'최종 방식':names[c['final_mode']],'검증된 실행':c['validated_executions'],
            '동일 범위 자료 수':c['processed_source_count'],'도구 실행시간(초)':c['ai_seconds'],'API 비용(달러)':c['api_cost_usd'],
            '판정 이유':a['reason'],'사람이 맡을 일':' / '.join(c['human_remaining'])})
    rows=mask(rows,repo.settings)
    if format=='html':
        import html
        body='<h1>기업 AI 전환 분석 결과</h1><p>'+html.escape(p['scope'])+'</p><p>'+html.escape(p['recommendation'])+'</p>'
        columns=['부서','업무명','보수적 점수','업무 전체','일부 활동','최종 방식','검증된 실행']
        body+='<table><thead><tr>'+''.join('<th>'+html.escape(k)+'</th>' for k in columns)+'</tr></thead><tbody>'
        for row in rows:body+='<tr>'+''.join('<td>'+html.escape(str(row[k]))+'</td>' for k in columns)+'</tr>'
        body+='</tbody></table><p>'+html.escape(p['financial_scope'])+'</p>'
        for row in rows:body+='<h2>'+html.escape(row['업무명'])+'</h2><p>'+html.escape(row['판정 이유'])+'</p><p>사람이 맡을 일: '+html.escape(row['사람이 맡을 일'])+'</p>'
        return ('<!doctype html><html lang="ko"><meta charset="utf-8"><title>기업 AI 전환 분석</title><style>body{font:16px/1.7 sans-serif;max-width:1200px;margin:40px auto;padding:20px}table{border-collapse:collapse;width:100%}td,th{border:1px solid #ddd;padding:10px;text-align:left}th{background:#eef7f4}</style>'+body+'</html>').encode('utf-8')
    if format=='csv':
        from .tools import spreadsheet_safe
        stream=io.StringIO();writer=csv.DictWriter(stream,fieldnames=list(rows[0]) if rows else ['업무명']);writer.writeheader()
        writer.writerows({k:spreadsheet_safe(v) for k,v in r.items()} for r in rows)
        return stream.getvalue().encode('utf-8-sig')
    content='# 기업 AI 전환 분석 결과\n\n'+f"작성: {p['generated_at']}\n\n{p['scope']}\n\n"
    content+=f"업무 {p['task_count']}개 · 활동 {p['activity_count']}개 · 전체 판정 완료 {p['task_count']}개 · 보조 적용 업무 {p['partial_o_tasks']}개\n\n"
    content+=p['recommendation']+'\n\n'+p['financial_scope']+'\n\n'
    content+='| 부서 | 업무 | 점수 | 전체 | 일부 | 최종 방식 | 검증 실행 |\n|---|---|---:|---|---|---|---:|\n'
    for row in rows:content+='| '+' | '.join(str(row[k]).replace('|','/') for k in ('부서','업무명','보수적 점수','업무 전체','일부 활동','최종 방식','검증된 실행'))+' |\n'
    for row in rows:content+='\n## '+row['업무명']+'\n\n'+row['판정 이유']+'\n\n사람이 맡을 일: '+row['사람이 맡을 일']+'\n'
    return content.encode('utf-8')
