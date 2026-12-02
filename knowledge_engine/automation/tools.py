"""Trusted read-only JSON tools. No generated Python, shell, arbitrary paths or remote writes."""
import csv
import io
import json
import re
from collections import Counter,defaultdict
from decimal import Decimal,InvalidOperation
from .repository import signature

DOCUMENT_INPUT={'type':'object','properties':{'source_ids':{'type':'array','items':{'type':'string'}}},'required':['source_ids'],'additionalProperties':True}


def library_audit(inputs,context):
    docs=context['documents'];groups=defaultdict(list);inventory=[]
    for doc in docs:
        groups[doc.get('content_hash') or signature(doc.get('text',''))].append(doc['source_id'])
        inventory.append({'source_id':doc['source_id'],'title':doc['title'],'platform':doc['platform'],
            'category':doc.get('category') or 'UNKNOWN','classification_basis':'existing_document_analysis' if doc.get('category') else 'unclassified',
            'updated_at':doc.get('updated_at'),'freshness_status':'UNKNOWN','access_status':doc['access_status']})
    return {'inventory':inventory,'duplicate_candidates':[v for k,v in groups.items() if k and len(v)>1],
        'needs_review':[x['source_id'] for x in inventory if x['category']=='UNKNOWN' or x['access_status']!='FETCHED'],
        'scope':'existing metadata/content hashes only; freshness requires an approved date policy'}


def finance_audit(inputs,context):
    """Use existing raw sheet rows; do not label column sums as balanced accounts."""
    from knowledge_engine.sheet_stats import tables_in
    tables=[];findings=[]
    for doc in context['documents']:
        if doc['platform']!='google_sheets':continue
        values=doc.get('sheet_values',{})
        for tab,rows in values.items():
            for number,headers,body,total_rows in tables_in(rows):
                sums={};dupes=defaultdict(list);identifier_rows=defaultdict(list);required=inputs.get('required_columns',[])
                labels=[str(h or '') for h in headers]
                if any(h not in labels for h in required):
                    findings.append({'source_id':doc['source_id'],'tab':tab,'type':'MISSING_REQUIRED_COLUMNS','columns':[h for h in required if h not in labels]})
                for row_number,row in body:
                    dupes[signature(row)].append(row_number)
                    if labels and re.search(r'\bID$',labels[0],re.I):
                        if not row or row[0] in (None,''):
                            findings.append({'source_id':doc['source_id'],'tab':tab,'raw_row':row_number,'type':'MISSING_RECORD_ID','column':labels[0]})
                        else:identifier_rows[str(row[0])].append(row_number)
                    for i,h in enumerate(labels):
                        if not re.search(r'금액|요청액|승인액|편성액|집행액|잔액|예정액',h) or i>=len(row):continue
                        if row[i] in (None,''):
                            findings.append({'source_id':doc['source_id'],'tab':tab,'raw_row':row_number,'type':'EMPTY_AMOUNT_REVIEW','column':h})
                        elif not isinstance(row[i],(int,float)) or isinstance(row[i],bool):
                            try:
                                amount=Decimal(str(row[i]).replace(',',''))
                                if not amount.is_finite():raise InvalidOperation
                            except InvalidOperation:
                                findings.append({'source_id':doc['source_id'],'tab':tab,'raw_row':row_number,'type':'AMOUNT_FORMAT_REVIEW','column':h})
                    for h in required:
                        if h in labels and (labels.index(h)>=len(row) or row[labels.index(h)] in (None,'')):
                            findings.append({'source_id':doc['source_id'],'tab':tab,'raw_row':row_number,'type':'MISSING_VALUE','column':h})
                for i,h in enumerate(labels):
                    if not h or re.search(r'ID|번호|날짜|일자|전화|연락',h,re.I):continue
                    nums=[Decimal(str(row[i])) for _,row in body if i<len(row) and isinstance(row[i],(int,float)) and not isinstance(row[i],bool)]
                    if nums:sums[h]=str(sum(nums))
                for numbers in dupes.values():
                    if len(numbers)>1:findings.append({'source_id':doc['source_id'],'tab':tab,'type':'EXACT_DUPLICATE_CANDIDATE','raw_rows':numbers})
                for numbers in identifier_rows.values():
                    if len(numbers)>1:findings.append({'source_id':doc['source_id'],'tab':tab,'type':'DUPLICATE_RECORD_ID','raw_rows':numbers})
                for total_row in total_rows:
                    cells=rows[total_row-1]
                    for i,h in enumerate(labels):
                        if h in sums and i<len(cells) and isinstance(cells[i],(int,float)):
                            expected=Decimal(sums[h]);actual=Decimal(str(cells[i]))
                            if actual!=expected:findings.append({'source_id':doc['source_id'],'tab':tab,'raw_row':total_row,'column':h,
                                'type':'COLUMN_TOTAL_MISMATCH','computed':str(expected),'recorded':str(actual)})
                tables.append({'source_id':doc['source_id'],'tab':tab,'header_raw_row':number,'headers':labels,
                    'data_rows':len(body),'column_sums':sums,'excluded_total_rows':total_rows})
    if not tables:raise ValueError('No accessible structured sheet tables')
    return {'tables':tables,'findings':findings,'row_scope':'index in stored nonempty rows, not Excel coordinates',
        'accounting_compliance':'UNKNOWN; column checks do not certify financial statements','writes_performed':False}


def handover_audit(inputs,context):
    task=context['task'];profile=context['profile']
    rows=[]
    for phase in task.get('procedure',[]):
        rows.append({'activity':phase['value'],'status':phase['status'],'evidence':phase.get('evidence',[])})
    return {'task_id':task['task_id'],'owner_roles':task.get('owner_roles',[]),'collaborating_departments':task.get('collaborating_departments',[]),
        'handover_checklist':rows,'approval_roles':task.get('approval_roles',[]),'related_task_ids':task.get('related_task_ids',[]),
        'missing_information':task.get('missing_information',[]),'conflicts':task.get('unresolved_conflicts',[]),
        'open_actions':[{'question':q,'owner':'UNKNOWN','due':'UNKNOWN'} for q in task.get('missing_information',[])],
        'scope':'Checklist from existing task evidence; outstanding real actions are not inferred from missing definitions'}


def calendar_audit(inputs,context):
    events=[];seen=set();counts=Counter()
    for doc in context['documents']:
        if doc['platform']!='google_calendar':continue
        for segment in doc.get('segments',[]):
            try:event=json.loads(segment['text'])
            except (ValueError,TypeError):continue
            key=(event.get('uid'),event.get('start'))
            if key in seen:continue
            seen.add(key);counts[str(event.get('start',''))[:7]]+=1
            events.append({'uid':key[0],'start':key[1],'end':event.get('end'),'summary':event.get('summary'),
                'source_id':doc['source_id'],'location':segment['location']})
    return {'events':events,'monthly_counts':dict(counts),'event_count':len(events),'completeness':'saved feed interval only'}


def feedback_audit(inputs,context):
    responses=inputs['responses'];field=inputs.get('field','feedback');counts=Counter();missing=0
    for row in responses:
        value=str(row.get(field,'')).strip()
        if value:counts[value]+=1
        else:missing+=1
    return {'response_count':len(responses),'missing':missing,'exact_response_counts':dict(counts),
        'recurring_exact_responses':{k:v for k,v in counts.items() if v>1},'semantic_themes':'UNKNOWN; exact text aggregation only'}


def validate_data(inputs,context):
    rows=inputs['rows'];required=inputs.get('required',[])
    missing=[{'row':i,'fields':[k for k in required if row.get(k) in (None,'')]} for i,row in enumerate(rows)]
    return {'rows':len(rows),'missing':[r for r in missing if r['fields']]}


def compare_documents(inputs,context):
    import difflib
    a,b=inputs['before'],inputs['after']
    return {'diff':list(difflib.unified_diff(a.splitlines(),b.splitlines(),lineterm='')),'identical':a==b}


def policy_check(inputs,context):
    text=inputs['text'];rules=inputs['rules'];findings=[]
    for rule in rules:
        found=rule['literal'] in text
        passed=not found if rule['kind']=='forbidden' else found
        findings.append({'rule_id':rule['id'],'passed':passed,'basis':'literal rule supplied before execution'})
    return {'findings':findings,'passed':all(f['passed'] for f in findings)}


def calculate(inputs,context):
    values=[Decimal(str(v)) for v in inputs['values']]
    if not values:raise ValueError('Nonempty numeric input required')
    if any(not v.is_finite() for v in values):raise ValueError('Nonfinite numeric input')
    op=inputs['operation']
    value=sum(values) if op=='sum' else sum(values)/len(values) if op=='mean' else min(values) if op=='min' else max(values)
    return {'result':str(value),'operation':op}


def report(inputs,context):
    result=inputs.get('steps',inputs);return {'markdown':'# 업무 실행 결과\n\n```json\n'+json.dumps(result,ensure_ascii=False,indent=2)+'\n```'}


def export_data(inputs,context):
    if inputs['format']=='json':return {'content':json.dumps(inputs['rows'],ensure_ascii=False),'media_type':'application/json'}
    buffer=io.StringIO();rows=inputs['rows'];columns=sorted({k for r in rows for k in r})
    writer=csv.DictWriter(buffer,fieldnames=columns);writer.writeheader()
    writer.writerows({k:spreadsheet_safe(v) for k,v in r.items()} for r in rows)
    return {'content':buffer.getvalue(),'media_type':'text/csv'}


def spreadsheet_safe(value):
    return "'"+value if isinstance(value,str) and value.lstrip().startswith(('=','+','-','@')) else value


def search_documents(inputs,context):
    query=inputs['query'].casefold();results=[]
    for doc in context['documents']:
        if query in (doc['title']+' '+doc.get('text','')).casefold():
            results.append({'source_id':doc['source_id'],'title':doc['title'],'matches':[
                s for s in doc.get('segments',[]) if query in s['text'].casefold()][:10]})
    return {'matches':results[:inputs.get('limit',12)]}


def structured_query(inputs,context):
    documents=[d for d in context['documents'] if d['platform']==inputs.get('platform',d['platform'])]
    return {'documents':[{'source_id':d['source_id'],'title':d['title'],'metadata':d.get('metadata',{})} for d in documents]}


def definition(name,fn,input_schema,paid=False):
    return {'name':name,'function':fn,'input_schema':input_schema,'output_schema':{'type':'object'},
        'permissions':['external_llm'] if paid else ['local_read'],'paid':paid,'error_policy':'record_and_stop',
        'cost_method':'existing_usage_tracker' if paid else 'local_compute_unpriced'}


REGISTRY={d['name']:d for d in [
    definition('library_audit',library_audit,DOCUMENT_INPUT),definition('finance_audit',finance_audit,DOCUMENT_INPUT),
    definition('handover_audit',handover_audit,{'type':'object'}),definition('calendar_audit',calendar_audit,DOCUMENT_INPUT),
    definition('feedback_audit',feedback_audit,{'type':'object','required':['responses'],'properties':{'responses':{'type':'array','items':{'type':'object'}}}}),
    definition('validate_data',validate_data,{'type':'object','required':['rows'],'properties':{'rows':{'type':'array','items':{'type':'object'}}}}),
    definition('compare_documents',compare_documents,{'type':'object','required':['before','after'],'properties':{'before':{'type':'string'},'after':{'type':'string'}}}),
    definition('policy_check',policy_check,{'type':'object','required':['text','rules'],'properties':{
        'text':{'type':'string'},'rules':{'type':'array','items':{'type':'object','required':['id','literal','kind'],
        'properties':{'kind':{'enum':['forbidden','required']},'literal':{'type':'string'},'id':{'type':'string'}}}}}}),
    definition('calculate',calculate,{'type':'object','required':['values','operation'],'properties':{'values':{'type':'array','items':{'type':'number'}},'operation':{'enum':['sum','mean','min','max']}}}),
    definition('report',report,{'type':'object'}),definition('export_data',export_data,{'type':'object','required':['rows','format'],'properties':{'rows':{'type':'array','items':{'type':'object'}},'format':{'enum':['csv','json']}}}),
    definition('search_documents',search_documents,{'type':'object','required':['query'],'properties':{'query':{'type':'string'},'limit':{'type':'integer','minimum':1,'maximum':50}}}),
    definition('structured_query',structured_query,{'type':'object'}),
]}


from .record_tools import records_review,code_policy_audit
REGISTRY['records_review']=definition('records_review',records_review,{'type':'object','required':['source_ids','kind'],
    'properties':{'source_ids':{'type':'array','items':{'type':'string'}},'kind':{'enum':['handover','feedback','brief']}}})
REGISTRY['code_policy_audit']=definition('code_policy_audit',code_policy_audit,DOCUMENT_INPUT)

TEMPLATES={
    'library_audit':{'pattern':r'자료실|자료.*관리|검색.*정리','objective':'기존 문서 분류·중복 후보 및 확인 필요 자료 점검'},
    'finance_audit':{'pattern':r'수입|지출|정산|회계','objective':'저장된 재무 시트의 형식·필수값·중복·열 합계 점검'},
    'handover_audit':{'pattern':r'인수인계|후속.*조치|운영.*자료','objective':'기존 근거 기반 인수인계 체크리스트·미확인 항목 정리'},
    'calendar_audit':{'pattern':r'교육.*운영|행사|예약','objective':'저장된 일정 중복 제거와 기간별 집계'},
    'feedback_audit':{'pattern':r'피드백|회고','objective':'사용자가 제공한 피드백의 정확 일치 집계'},
    'llm_draft':{'pattern':r'홍보|문안|회고|자료','objective':'기존 근거에 연결된 초안 작성; 사람 검토 필수'},
}
