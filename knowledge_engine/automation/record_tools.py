"""Read-only work products extracted from actual saved records, never fictional action lists."""
import re


def records_review(inputs,context):
    kind=inputs['kind'];rows=[];seen=set()
    patterns={'handover':r'인수인계|후속|미완료|담당|조치|기한|마감|넘겨|전달',
        'feedback':r'피드백|회고|개선|불편|문제|의견|아쉬|잘된|설문',
        'brief':r'일정|일시|장소|대상|모집|행사|교육|신청|공지|참여'}
    for doc in context['documents']:
        for segment in doc.get('segments',[]):
            text=segment['text'].strip()
            if not re.search(patterns[kind],text):continue
            key=(doc['source_id'],segment['location'])
            if key in seen:continue
            seen.add(key)
            dates=re.findall(r'20\d{2}[-./년 ]\s*\d{1,2}(?:[-./월 ]\s*\d{1,2})?',text)
            rows.append({'source_id':doc['source_id'],'source_title':doc['title'],'location':segment['location'],
                'quote':text[:1800],'recorded_dates':dates,'record_type':'원문에 기록된 요청·규정·논의',
                'completion_status':'완료' if re.search(r'완료했|완료됨|처리 완료|조치 완료',text) else '미완료 명시' if re.search(r'미완료|아직.*(못|않)|미처리|보류',text) else '완료 여부를 단정하지 않는 기록'})
    rows=rows[:300]
    if not rows:raise ValueError('Selected records contain no relevant evidence excerpts')
    result={'kind':kind,'records':rows,'record_count':len(rows),'source_count':len({r['source_id'] for r in rows}),
        'scope':'저장 자료의 명시적 기록만 추출. 지시·계획을 실제 수행 실적으로 바꾸지 않음',
        'human_review':['담당자·기한·현재 이행 상태를 원문 맥락에서 확인','정책 변경과 외부 게시·승인은 사람이 수행']}
    if kind=='feedback':
        result['theme_counts']={label:sum(bool(re.search(pattern,r['quote'])) for r in rows) for label,pattern in
            [('교육 내용','내용|커리큘럼|난이도'),('운영과 일정','운영|일정|시간|장소'),('도구와 접근','API|키|접근|설치|환경'),('참여와 제출','참여|출석|제출|과제')]}
        result['count_basis']='주제가 등장한 근거 구절 수. 응답자 수·만족도·실제 발생 빈도가 아님'
    if kind=='brief':
        result['draft']='# '+context['task']['task_name']['value']+' — 안내 초안\n\n'+ '\n\n'.join(
            '- '+r['quote'][:400]+'\n  근거: '+r['source_title'] for r in rows[:8])+'\n\n게시 전 일정·대상·모집 상태와 문구를 담당자가 확인하세요.'
        result['generation_method']='기존 문구의 근거 인용과 편집. 새 LLM 문안 생성 또는 게시를 수행하지 않음'
    return result


def code_policy_audit(inputs,context):
    findings=[];files=[];rules=[('PRIVATE_KEY',r'-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----'),
        ('TOKEN_LITERAL',r'(?:sk-[A-Za-z0-9_-]{16,}|gh[pousr]_[A-Za-z0-9]{20,})'),
        ('CREDENTIAL_ASSIGNMENT',r'(?i)(?:api[_-]?key|password|secret|token)\s*[:=]\s*[\"\'][^\"\'\s]{12,}[\"\']')]
    for doc in context['documents']:
        if doc['platform']!='github':continue
        files.append({'source_id':doc['source_id'],'title':doc['title'],'lines':sum(len(s['text'].splitlines()) for s in doc.get('segments',[]))})
        for segment in doc.get('segments',[]):
            for line_number,line in enumerate(segment['text'].splitlines(),1):
                for rule,pattern in rules:
                    if re.search(pattern,line):findings.append({'source_id':doc['source_id'],'location':segment['location'],
                        'line_in_segment':line_number,'rule':rule,'message':'비밀정보처럼 보이는 문자열. 예제 여부와 실제 유효성은 사람이 확인. 값은 표시하지 않음.'})
    if not files:raise ValueError('No saved repository files in input scope')
    return {'files':files,'findings':findings,'file_count':len(files),'finding_count':len(findings),
        'scope':'저장된 파일의 정적 패턴 검사. 실시간 PR 차이·모든 취약점·유효한 비밀 여부를 판정하지 않음',
        'human_review':['노출 의심 위치 확인','실제 키 폐기·교체 및 병합 승인','최신 저장소와 실제 변경 차이 검토']}
