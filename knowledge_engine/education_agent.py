"""Local education preparation: source tables -> validated fields -> transactional board.

No network or model calls: the collected tables already have explicit fields. Prose
requiring interpretation stays unknown instead of triggering paid analysis.
"""
import json
import re
import sqlite3
import time
import uuid
from copy import deepcopy
from datetime import datetime
from .storage import now

TASK_ID = 'task_c5b4fb62c1c4235d'
REPO = 'https://github.com/not-hateslop-inc/edu-2026h1-mcp-docker'
SESSIONS = ('EDU-2026-H1-11', 'EDU-2026-H1-12')
LABELS = {'date': '교육 날짜', 'schedule': '교육 시작·종료 시각', 'preparation': '실습 준비물',
          'practice': '회차 전용 실습 경로', 'submission': '제출 방법'}


def fact(doc, segment, value, sessions, **extra):
    return dict(value=value, session_ids=list(sessions), evidence=[{
        'source_id': doc.source_id, 'location': segment.location, 'quote': segment.text,
        'url': doc.url, 'title': doc.title}], **extra)


def empty_packet(session_id, demo=False):
    return dict(session_id=session_id, demo=demo, fields={key: [] for key in LABELS})


def extract_inputs(documents):
    """Parse only known, explicitly labelled source formats; never use task summaries."""
    packets={sid: empty_packet(sid) for sid in SESSIONS}
    headers=[]
    docs=[d for d in documents if d.access_status=='FETCHED'
          and d.metadata.get('analysis_scope',{}).get('included',True)]
    for doc in docs:
        for segment in doc.segments:
            text=segment.text
            match=re.search(r'과정\s+사내 AI 정기 교육 (\d{4}) 상반기\s*·\s*(\d+)회차',text)
            if not match:continue
            sid=f'EDU-{match[1]}-H1-{int(match[2]):02}'
            if sid not in packets:continue
            dates=re.search(r'일시\s+(\d{4}-\d{2}-\d{2})',text)
            if dates:
                packets[sid]['fields']['date'].append(fact(doc,segment,dates[1],[sid]))
                headers.append((sid,doc.title,dates[1]))
            prep=re.search(r'준비물\s+(.+?)(?=\n\s*실습 저장소|$)',text,re.S)
            if prep:packets[sid]['fields']['preparation'].append(fact(doc,segment,prep[1].strip(),[sid]))
    for doc in docs:
        repo=doc.url.rstrip('/')==REPO
        readmes=[s for s in doc.segments if s.location.startswith('README.md@')]
        scopes=[sid for sid in SESSIONS if any(sid in s.text for s in readmes)] if repo else []
        for segment in doc.segments:
            text=segment.text
            if repo and segment.location.startswith('README.md@'):
                for path,number in re.findall(r'\|\s*`([^`]+)`\s*\|\s*(\d+)\s*\|',text):
                    sid=f'EDU-2026-H1-{int(number):02}'
                    if sid in scopes:
                        packets[sid]['fields']['practice'].append(fact(doc,segment,path,[sid],
                            link=REPO+'/tree/'+segment.location.split('@',1)[1]+'/'+path))
            if repo and segment.location.startswith('CONTRIBUTING.md@') and all(
                    word in text for word in ('Fork','Clone','브랜치','Push','Pull Request')):
                for sid in scopes:
                    packets[sid]['fields']['submission'].append(fact(doc,segment,text.strip(),scopes,
                        link=REPO+'/blob/'+segment.location.split('@',1)[1]+'/CONTRIBUTING.md'))
            if doc.platform!='google_calendar' or not segment.location.startswith('event:'):continue
            try:event=json.loads(text)
            except (ValueError,TypeError):continue
            if event.get('status')=='CANCELLED':continue
            for sid in SESSIONS:
                explicit=sid in text
                joined=any(sid==hsid and title==event.get('summary') and
                           date==event.get('start','')[:10] for hsid,title,date in headers)
                if explicit or joined:
                    packets[sid]['fields']['schedule'].append(fact(doc,segment,event.get('start',''),[sid],
                        end=event.get('end',''),calendar_join='explicit_id' if explicit else 'title_and_date'))
    return packets


def apply_team_schedule(packet, settings):
    """Use an explicitly selected team policy only for matching all-day source dates."""
    result=deepcopy(packet)
    policy=json.loads(settings.path('EDUCATION_OPERATION_PATH','./config/education_operation.json').read_text(encoding='utf-8-sig'))
    if packet['session_id'] not in policy['session_ids']:raise ValueError('팀 시연시간 적용 대상 회차가 아닙니다')
    if policy['timezone']!='Asia/Seoul':raise ValueError('팀 시연시간의 시간대는 Asia/Seoul이어야 합니다')
    for key in ('start','end'):
        if not re.fullmatch(r'\d{2}:\d{2}',policy[key]):raise ValueError('교육 시각 형식은 HH:MM이어야 합니다')
        datetime.strptime(policy[key],'%H:%M')
    if policy['end']<=policy['start']:raise ValueError('교육 종료 시각은 시작 시각보다 늦어야 합니다')
    dates={v['value'] for v in packet['fields']['date']}
    schedules=packet['fields']['schedule']
    if len(dates)!=1 or not schedules:return result
    date=next(iter(dates))
    from datetime import date as Date, timedelta
    try:
        day=Date.fromisoformat(date)
        for item in schedules:
            # Never replace official timed events, invalid intervals or date conflicts.
            if item['value']!=date or Date.fromisoformat(item.get('end',''))!=day+timedelta(days=1):return result
    except (ValueError,TypeError):return result
    result['team_schedule']=True
    result['team_schedule_policy']=policy
    result['source_schedule']=deepcopy(schedules)
    value=date+'T'+policy['start']+':00+09:00';end=date+'T'+policy['end']+':00+09:00'
    result['fields']['schedule']=[dict(value=value,end=end,session_ids=[packet['session_id']],
        origin='team_setting',evidence=[{'source_id':'team:education_operation','location':'config/education_operation.json',
        'quote':value+' ~ '+end+' · '+policy['basis'],'url':'','title':policy['basis']}])]
    return result


def execution_label(record):
    origin='시연용 합성 데이터' if record['demo'] else ('저장 자료 + 팀 시연시간' if record.get('input_snapshot',{}).get('team_schedule') else '실제 저장 자료')
    return origin+' · '+record['session_id']+' · '+record.get('status','')+' · '+record.get('started_at','')


def demo_inputs():
    """Isolated synthetic happy path; never supplement a real packet with invented times."""
    sid=SESSIONS[0];packet=empty_packet(sid,True)
    values={'date':'2026-05-14','schedule':'2026-05-14T14:00:00+09:00',
            'preparation':'시연용 노트북, Node.js', 'practice':'mcp_server/server.py',
            'submission':'시연용: Fork → Clone → 브랜치 → 커밋·Push → 원본 저장소 Pull Request'}
    for key,value in values.items():
        extra={'end':'2026-05-14T15:30:00+09:00'} if key=='schedule' else {}
        quote=value+(' / '+extra['end'] if extra else '')
        packet['fields'][key]=[dict(value=value,session_ids=[sid],evidence=[{
            'source_id':'demo:education','location':key,'quote':quote,
            'url':'','title':'시연용 합성 입력 (회사 원문 아님)'}],**extra)]
    return packet


def validate(packet, trusted):
    reasons=[];fields=packet.get('fields',{})
    if any(packet.get(k)!=trusted.get(k) for k in ('team_schedule','team_schedule_policy','source_schedule')):
        reasons.append('팀 시연시간 설정 또는 원문 일정 기록 불일치')
    if packet.get('session_id')!=trusted['session_id'] or packet.get('demo')!=trusted['demo']:
        reasons.append('회차 또는 실제·시연 구분 불일치')
    for key,label in LABELS.items():
        values=fields.get(key,[])
        if not values:reasons.append(label+' 누락: 확인 필요')
        for item in values:
            if packet['session_id'] not in item.get('session_ids',[]):
                reasons.append(label+': 다른 회차 자료 혼입')
            if item not in trusted['fields'][key]:
                reasons.append(label+': 원문·회차·값에 대응하는 검증된 근거 없음')
            if not item.get('value','').strip() or not item.get('evidence'):
                reasons.append(label+': 필수값 또는 근거 누락')
    dates={x['value'] for x in fields.get('date',[])}
    if len(dates)>1:reasons.append('교육 날짜 충돌')
    intervals=set()
    for value in fields.get('schedule',[]):
        try:
            start=value['value'];end=value.get('end','')
            if 'T' not in start or 'T' not in end:raise ValueError()
            a=datetime.fromisoformat(start);b=datetime.fromisoformat(end)
            if a.utcoffset() is None or b.utcoffset() is None or b<=a:raise ValueError()
            from zoneinfo import ZoneInfo
            a=a.astimezone(ZoneInfo('Asia/Seoul'));b=b.astimezone(ZoneInfo('Asia/Seoul'))
            intervals.add((a.isoformat(),b.isoformat()))
            if dates and a.date().isoformat() not in dates:reasons.append('문서 날짜와 캘린더 일정 충돌')
        except (ValueError,TypeError,KeyError):
            reasons.append('교육 시작·종료 시각 확인 필요 (종일 일정은 교육 시각으로 사용 불가)')
    if len(intervals)>1:reasons.append('캘린더 일정 충돌')
    return list(dict.fromkeys(reasons))


def assessment(task, packet):
    from .education_reporting import readiness
    check=readiness(packet)
    return [
        {'평가 항목':'필수 입력 충족','판단':str(check['satisfied'])+'/'+str(check['required']),
         '근거':'코드로 검증한 입력 충족 수 (AI 대체 점수 아님). 확인 필요: '+(' · '.join(check['missing']) or '없음')},
        {'평가 항목':'기술적 가능성','판단':'조건부 가능','근거':'저장 원문의 명시된 표·경로·제출 지침을 추출해 공지를 작성하고 로컬 게시판에 저장 가능'},
        {'평가 항목':'결과 검증 가능성','판단':'코드 검증 가능','근거':'회차·원문 대응, 필수값, 시간대·일정 충돌, 게시 저장·중복 검증'},
        {'평가 항목':'오류 위험','판단':'사람 확인 필요','근거':'공용 저장소의 다른 회차 경로, 종일 일정, 상충 자료는 게시 보류. 원문 자체의 정확성과 최신성은 담당자 확인 필요'},
        {'평가 항목':'경제성','판단':'확인 필요','근거':'사람 수동 처리 시간·비용, AI 운영·검토 시간과 비용을 실측한 뒤 비교. 점수·절감률·필요 인력은 산출하지 않음'},
        {'평가 항목':'소요 시간·승인권자','판단':'확인 필요','근거':'업무 정의서에 확인된 승인 절차·회차별 처리 시간 없음'},
    ]


def init_tables(store):
    store.db.executescript('''
    CREATE TABLE IF NOT EXISTS education_board(
      run TEXT,task TEXT,session TEXT,demo INTEGER,post_id TEXT UNIQUE,value TEXT NOT NULL,
      PRIMARY KEY(run,task,session,demo));
    CREATE TABLE IF NOT EXISTS education_executions(
      execution_id TEXT PRIMARY KEY,run TEXT,task TEXT,session TEXT,demo INTEGER,value TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS education_reports(
      report_id TEXT PRIMARY KEY,run TEXT,task TEXT,execution_id TEXT,value TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS education_measurements(
      measurement_id TEXT PRIMARY KEY,execution_id TEXT,value TEXT NOT NULL);
    ''')


def notice(packet):
    fields=packet['fields'];prefix='[시연용 합성 데이터] ' if packet['demo'] else ''
    if packet.get('team_schedule'):prefix='[팀 설정 시연시간 적용] '
    lines=[prefix+packet['session_id']+' 실습 준비 및 참가자 공지']
    if packet.get('team_schedule'):lines.append(packet['team_schedule_policy']['basis'])
    for key,label in LABELS.items():
        lines.append('\n'+label)
        seen=set()
        for item in fields[key]:
            value=item['value']+(' ~ '+item['end'] if key=='schedule' else '')
            if value in seen:continue
            seen.add(value);lines.append(value)
            if item.get('link'):lines.append(item['link'])
    lines.append('\n근거 링크·위치')
    seen=set()
    for items in fields.values():
        for item in items:
            for evidence in item['evidence']:
                label=evidence['title']+' | '+evidence['source_id']+' | '+evidence['location']
                if label not in seen:
                    lines.append(label+'\n'+(evidence['url'] or evidence['title']));seen.add(label)
    return '\n'.join(lines)


def execute(store, session_id, *, demo=False, packet=None, trigger="local_call", team_schedule=False, draft_id=None):
    if session_id not in SESSIONS:raise ValueError('지원하지 않는 회차')
    started=now();clock=time.perf_counter()
    trusted=demo_inputs() if demo else extract_inputs(store.documents())[session_id]
    if team_schedule and demo:raise ValueError('합성 입력과 팀 시연시간 모드는 별도입니다')
    if team_schedule:trusted=apply_team_schedule(trusted,store.s)
    if demo and session_id!=SESSIONS[0]:raise ValueError('시연용 입력은 11회차만 제공')
    packet=deepcopy(packet if packet is not None else trusted)
    reasons=validate(packet,trusted)
    prepared_body=None;draft=None
    if draft_id is not None:
        from .education_llm import approved_draft
        try:draft,prepared_body=approved_draft(store,draft_id,trusted)
        except ValueError as exc:reasons.append(str(exc))
    record=dict(execution_id=uuid.uuid4().hex,run_id=store.run_id,task_id=TASK_ID,
        session_id=session_id,demo=demo,started_at=started,input_snapshot=packet,
        status='HELD' if reasons else 'READY',reasons=reasons,post_id=None,
        trigger={'kind':trigger,'recorded_at':started,'actor':'미확인 (사용자·자동화 구분 미확인)'},
        human_interventions=([{'action':'Streamlit 시험 실행 버튼 요청','recorded_at':started,
                              'active_seconds':None,'measurement':'미측정','actor_verified':False}]
                             if trigger=='streamlit_button' else []),
        api={'calls':0,'cost_usd':0.0,'basis':'이번 실행은 로컬 표 추출·검증·게시만 수행. 과거 수집·분석 비용 제외'},
        comparison={'manual_seconds':None,'manual_cost_krw':None,'ai_human_seconds':None,
                    'accuracy':'미측정','savings':'미측정'})
    if draft_id is not None:record.update(draft_id=draft_id,generator='existing_llm')
    if draft is not None:
        record.update(generation_api=draft['api'])
        record['human_interventions'].append({'action':'모델 서술·근거 검토 후 로컬 게시 요청',
            'recorded_at':draft['review']['at'],'reviewer':draft['review']['reviewer'],
            'active_seconds':None,'measurement':'미측정','actor_verified':False})
        record['api']['basis']='게시 단계의 API 호출은 0. 초안 생성 사용량은 generation_api에 별도 기록하며 합산 시 draft_id로 중복 제거.'
    init_tables(store)
    try:
        with store.db:
            if not reasons:
                post=dict(post_id=uuid.uuid4().hex,created_at=now(),session_id=session_id,demo=demo,
                          body=prepared_body if prepared_body is not None else notice(packet),input_snapshot=packet)
                store.db.execute('INSERT OR IGNORE INTO education_board VALUES (?,?,?,?,?,?)',
                    (store.run_id,TASK_ID,session_id,int(demo),post['post_id'],json.dumps(post,ensure_ascii=False)))
                saved=json.loads(store.db.execute('SELECT value FROM education_board WHERE run=? AND task=? AND session=? AND demo=?',
                    (store.run_id,TASK_ID,session_id,int(demo))).fetchone()[0])
                record['post_id']=saved['post_id']
                record['reused_post']=saved['post_id']!=post['post_id']
                # An existing announcement is immutable: changed input requires human review.
                if prepared_body is not None and saved['body']!=prepared_body:
                    record.update(status='HELD',reasons=['같은 회차에 다른 공지가 이미 있습니다. 기존 공지를 덮어쓰지 않았습니다'],post_id=None)
                if saved['input_snapshot']!=packet:
                    record.update(status='HELD',reasons=['기존 공지와 입력이 변경됨: 담당자가 기존 공지 확인 필요'],post_id=None)
            record.update(finished_at=now(),elapsed_seconds=round(time.perf_counter()-clock,6))
            store.db.execute('INSERT INTO education_executions VALUES (?,?,?,?,?,?)',
                (record['execution_id'],store.run_id,TASK_ID,session_id,int(demo),json.dumps(record,ensure_ascii=False)))
    except sqlite3.Error as exc:
        # The post is rolled back before recording failure in a fresh transaction.
        record.update(status='FAILED',post_id=None,reasons=['게시·기록 저장 실패: '+type(exc).__name__],
                      finished_at=now(),elapsed_seconds=round(time.perf_counter()-clock,6))
        with store.db:
            store.db.execute('INSERT INTO education_executions VALUES (?,?,?,?,?,?)',
                (record['execution_id'],store.run_id,TASK_ID,session_id,int(demo),json.dumps(record,ensure_ascii=False)))
    return record


def history(store):
    init_tables(store)
    runs=[json.loads(row[0]) for row in store.db.execute(
        'SELECT value FROM education_executions WHERE run=? AND task=? ORDER BY rowid DESC',(store.run_id,TASK_ID))]
    posts=[json.loads(row[0]) for row in store.db.execute(
        'SELECT value FROM education_board WHERE run=? AND task=? ORDER BY rowid DESC',(store.run_id,TASK_ID))]
    return runs,posts


def measurement_record(store, execution_id, values, note, *, scope="", same_scope_confirmed=False):
    allowed={'manual_seconds','manual_cost_krw','ai_human_seconds','ai_cost_krw',
        'reviewed_items','correct_items','manual_reviewed_items','manual_correct_items',
        'manual_exception_cases','manual_handled_exceptions','ai_exception_cases','ai_handled_exceptions'}
    if set(values)-allowed or not note.strip():raise ValueError('실측 근거 메모가 필요합니다')
    if not values:raise ValueError('실측값을 하나 이상 입력하세요')
    if not isinstance(same_scope_confirmed,bool) or not isinstance(scope,str):raise ValueError('비교 범위 확인값 오류')
    if same_scope_confirmed and not scope.strip():raise ValueError('동일 범위 확인 시 비교 범위를 적어 주세요')
    if any(isinstance(v,bool) or not isinstance(v,(float,int)) or not __import__('math').isfinite(v) or v<0 for v in values.values()):
        raise ValueError('실측값은 0 이상의 유한한 수여야 합니다')
    for denominator,numerator in [('reviewed_items','correct_items'),
            ('manual_reviewed_items','manual_correct_items'),
            ('manual_exception_cases','manual_handled_exceptions'),('ai_exception_cases','ai_handled_exceptions')]:
        if (denominator in values)!=(numerator in values):raise ValueError('검토·예외 전체 건수와 성공 건수를 함께 입력하세요')
        if any(k in values and not float(values[k]).is_integer() for k in (denominator,numerator)):
            raise ValueError('검토·예외 건수는 정수여야 합니다')
        if values.get(numerator,0)>values.get(denominator,0):raise ValueError('성공 건수가 전체 건수보다 많습니다')
    if not store.db.execute('SELECT 1 FROM education_executions WHERE execution_id=? AND run=? AND task=?',
                            (execution_id,store.run_id,TASK_ID)).fetchone():raise ValueError('실행 기록 없음')
    measurement=dict(measurement_id=uuid.uuid4().hex,execution_id=execution_id,recorded_at=now(),values=values,note=note.strip(),
        scope=scope.strip(),same_scope_confirmed=same_scope_confirmed,basis='사용자 입력 실측값 (독립 검증 전)')
    return measurement


def save_measurement(store, execution_id, values, note, *, scope="", same_scope_confirmed=False):
    measurement=measurement_record(store,execution_id,values,note,scope=scope,same_scope_confirmed=same_scope_confirmed)
    with store.db:
        store.db.execute('INSERT INTO education_measurements VALUES (?,?,?)',
                         (measurement['measurement_id'],execution_id,json.dumps(measurement,ensure_ascii=False,allow_nan=False)))
    return measurement


def measurements(store, execution_id):
    return [{**json.loads(raw),'measurement_id':identity} for identity,raw in store.db.execute(
        'SELECT measurement_id,value FROM education_measurements WHERE execution_id=? ORDER BY rowid',(execution_id,))]
