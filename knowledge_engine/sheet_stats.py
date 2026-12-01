"""Deterministic workbook summaries; applicant records stay local."""
from collections import Counter
from decimal import Decimal
import json
import re
from .schemas import Segment


def tables_in(rows):
    """Detect short, named header rows after titles, including multiple tables/tab."""
    labels=re.compile(r'ID|반기|금액|구분|상태|담당|요청|기준|결과|지원|부서|처리|허용|규칙|성명|전형|이름|수입|지출|편성액|잔액')
    starts=[]
    for i,row in enumerate(rows):
        cells=[v for v in row if v is not None and v!='']
        if not cells:continue
        if len(cells)==4 and cells[0]=='관리 부서' and cells[2]=='관리 담당자':continue
        if any(isinstance(v,(int,float)) for v in cells):continue
        if re.match(r'^[A-Z]{2,8}-[A-Z0-9-]+$',str(cells[0])):continue
        short=[v for v in cells if isinstance(v,str) and len(v)<=25 and not re.search(r'\d{4}[-/]',v)]
        hits=sum(bool(labels.search(v)) for v in short)
        if (hits>=3 and len(short)>=len(cells)*.7) or (i==0 and len(cells)>=2 and hits>=1):starts.append(i)
    if not starts:starts=[max(range(min(10,len(rows))),key=lambda i:sum(isinstance(v,str) and bool(v) for v in rows[i]))]
    for n,start in enumerate(starts):
        end=starts[n+1] if n+1<len(starts) else len(rows)
        body=[];totals=[]
        for number in range(start+1,end):
            row=rows[number]
            if not any(v is not None and v!='' for v in row):
                if body:break
                continue
            if sum(v is not None and v!='' for v in row)<2:continue
            if re.search(r'^(합계|총계|소계|총합)$',str(next((v for v in row if v is not None),''))):totals.append(number+1);continue
            body.append((number+1,row))
        yield start+1,rows[start],body,totals


def annotate_sheet(doc):
    raw=json.loads(doc.raw_content);values=raw.get('values',{})
    summaries=[];headers={};sensitive=any(re.search(r'지원자|채용',name) for name in values)
    for name,rows in values.items():
        if not rows:continue
        table_list=list(tables_in(rows));header=table_list[0][1];headers[name]=[{'row':n,'columns':h} for n,h,_,_ in table_list]
        summary={'tab':name,'rows_including_header':len(rows),'data_rows':sum(len(body) for _,_,body,_ in table_list),
                 'preamble':rows[:table_list[0][0]-1],'tables':[]}
        for header_row,header,body,total_rows in table_list:
          header_text=json.dumps(header,ensure_ascii=False)
          header_location=next((seg.location for seg in doc.segments if seg.location.startswith(name+'!') and seg.text==header_text),None)
          table={'header_row':header_row,'row_number_scope':'index_in_nonempty_raw_rows_not_excel_coordinate',
                 'header_location':header_location,'data_row_count':len(body),'total_rows_excluded_from_sums':total_rows,
                 'headers':header,'numeric_columns':{},'workflow_counts':{}}
          for col,label in enumerate(header):
            label=str(label or '')
            if not label:continue
            column=[row[col] if col<len(row) else None for _,row in body]
            if not re.search(r'ID|번호|전화|연락|날짜|일자|이름|성명|이메일|주소',label,re.I):
                numeric=[Decimal(str(v)) for v in column if isinstance(v,(int,float)) and not isinstance(v,bool)]
                if numeric:table['numeric_columns'][label]={'count':len(numeric),'sum':str(sum(numeric)),
                    'min':str(min(numeric)),'max':str(max(numeric)),'note':'Column sum only; no accounting interpretation or double-count elimination'}
            if re.search(r'상태|단계|구분|직무|전형|부서|유형|결과|분야',label):
                counts=Counter(str(v) for v in column if v is not None and len(str(v))<60)
                if len(counts)<=50:table['workflow_counts'][label]=dict(counts)
          summary['tables'].append(table)
        summaries.append(summary)
        location='computed:sheet:'+name
        text='Python으로 원본 시트에서 계산한 집계(개인별 값 제외): '+json.dumps(summary,ensure_ascii=False)
        existing=next((s for s in doc.segments if s.location==location),None)
        if existing:existing.text=text
        else:doc.segments.append(Segment(location=location,text=text))
    doc.metadata.update(column_headers=headers,structured_summaries=summaries)
    if sensitive:
        doc.metadata['privacy_mode']='AGGREGATES_ONLY'
        doc.metadata['analysis_locations']=['computed:sheet:'+name for name in values]
        doc.metadata['privacy_note']='Applicant row values are kept locally; only deterministic non-personal aggregates enter AI analysis.'
    else:
        # Repetitive transaction values are summarized deterministically. Keep the
        # original headers, management context and full policy/rules rows for AI.
        policy_tabs={name for name,lists in headers.items() if any(any(re.search(r'허용 작업|처리 기준|규칙 유형|업무 절차',str(v)) for v in t['columns']) for t in lists)}
        allowed=[]
        for seg in doc.segments:
            tab=seg.location.split('!',1)[0]
            if seg.location.startswith('computed:') or tab in policy_tabs or any(word in seg.text for word in ('관리 부서','가상 데이터','주식회사')):
                allowed.append(seg.location)
            elif any(seg.text==json.dumps(t['columns'],ensure_ascii=False) for t in headers.get(tab,[])):allowed.append(seg.location)
        doc.metadata['analysis_locations']=allowed
        doc.metadata['analysis_scope_note']='All rows retained locally; AI receives Python aggregates, original header/management context and full policy rows. Individual transaction audit is outside this task analysis.'
    return doc
