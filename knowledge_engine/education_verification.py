"""Fault-injection checks using the production executor and isolated SQLite boards."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import sqlite3
import time
from types import SimpleNamespace
import uuid
from .education_agent import TASK_ID, SESSIONS, LABELS, extract_inputs, apply_team_schedule, validate, execute, init_tables
from .storage import now


def init_verifications(store):
    store.db.execute("CREATE TABLE IF NOT EXISTS education_verifications(id TEXT PRIMARY KEY,run TEXT,task TEXT,value TEXT NOT NULL)")
    store.db.commit()


def verifications(store):
    init_verifications(store)
    return [json.loads(r[0]) for r in store.db.execute(
        'SELECT value FROM education_verifications WHERE run=? AND task=? ORDER BY rowid DESC',(store.run_id,TASK_ID))]


def run_verification(store, session_id, *, team_schedule=True):
    if session_id not in SESSIONS or type(team_schedule) is not bool:raise ValueError('회차 또는 팀 시간 설정 오류')
    started=now(); clock=time.perf_counter(); docs=store.documents()
    packets=extract_inputs(docs); baseline=deepcopy(packets[session_id])
    if team_schedule:baseline=apply_team_schedule(baseline,store.s)
    blockers=validate(baseline,baseline)
    cases=[('ready','일치하는 입력의 정상 게시','READY',None,1),
           ('repeat','같은 회차 재실행 중복 방지','READY',None,1)]
    cases += [('missing_'+key,label+' 누락','HELD',label+' 누락',0) for key,label in LABELS.items()]
    cases += [('mixed','다른 회차 실습 자료 혼입','HELD','다른 회차',0),
              ('forged','혼입 자료의 회차 표시 변조','HELD','검증된 근거 없음',0),
              ('evidence','실습 근거 제거','HELD','근거 누락',0),
              ('conflict','다른 시간의 일정 추가','HELD','캘린더 일정 충돌',0),
              ('storage','게시 저장 실패와 롤백','FAILED','게시·기록 저장 실패',0)]
    results=[]
    for key,title,expected,reason,post_count in cases:
        item={'case_id':key,'title':title,'expected_status':expected,'expected_posts':post_count,
              'fault_injected':key not in ('ready','repeat'),'status':'NOT_RUN','reasons':[]}
        if blockers:
            item['reasons']=['정상 입력 선행 조건 미충족: '+r for r in blockers];results.append(item);continue
        packet=deepcopy(baseline)
        if key.startswith('missing_'):packet['fields'][key.removeprefix('missing_')]=[]
        elif key in ('mixed','forged'):
            other=next(s for s in SESSIONS if s!=session_id)
            foreign=deepcopy(packets[other]['fields']['practice'])
            if not foreign:
                item['reasons']=['다른 회차의 실습 자료가 없어 시험하지 않음'];results.append(item);continue
            if key=='forged':
                for fact in foreign:fact['session_ids']=[session_id]
            packet['fields']['practice']=foreign
        elif key=='evidence':
            for fact in packet['fields']['practice']:fact['evidence']=[]
        elif key=='conflict':
            from datetime import datetime,timedelta
            conflict=deepcopy(packet['fields']['schedule'][0])
            conflict['value']=(datetime.fromisoformat(conflict['value'])+timedelta(minutes=15)).isoformat()
            conflict['end']=(datetime.fromisoformat(conflict['end'])+timedelta(minutes=15)).isoformat()
            packet['fields']['schedule'].append(conflict)
        # Each case has its own board; no test execution enters the user's history.
        db=sqlite3.connect(':memory:')
        isolated=SimpleNamespace(db=db,s=store.s,run_id='verification_'+uuid.uuid4().hex,documents=lambda:deepcopy(docs))
        try:
            init_tables(isolated)
            if key=='storage':
                db.execute("CREATE TRIGGER reject_post BEFORE INSERT ON education_board BEGIN SELECT RAISE(ABORT,'injected storage failure'); END")
                db.commit()
            first=execute(isolated,session_id,packet=packet,team_schedule=team_schedule,trigger='isolated_verification')
            result=execute(isolated,session_id,packet=packet,team_schedule=team_schedule,trigger='isolated_verification') if key=='repeat' else first
            actual_posts=db.execute('SELECT count(*) FROM education_board').fetchone()[0]
            executions=db.execute('SELECT count(*) FROM education_executions').fetchone()[0]
            passed=(result['status']==expected and actual_posts==post_count and
                    (reason is None or any(reason in r for r in result['reasons'])))
            if expected=='READY':passed=passed and bool(result['post_id'])
            else:passed=passed and result['post_id'] is None
            if key=='repeat':passed=passed and result.get('reused_post') is True and first['post_id']==result['post_id'] and executions==2
            item.update(status='PASS' if passed else 'FAIL',actual_status=result['status'],actual_posts=actual_posts,
                execution_records=executions,reasons=result['reasons'],input_snapshot=packet,
                output_body=(json.loads(db.execute('SELECT value FROM education_board LIMIT 1').fetchone()[0])['body'] if actual_posts else None))
        finally:db.close()
        results.append(item)
    counts={status:sum(r['status']==status for r in results) for status in ('PASS','FAIL','NOT_RUN')}
    value={'verification_id':uuid.uuid4().hex,'run_id':store.run_id,'task_id':TASK_ID,'session_id':session_id,
        'kind':'isolated_fault_injection','synthetic_test':True,'company_observation':False,
        'started_at':started,'finished_at':now(),'elapsed_seconds':round(time.perf_counter()-clock,6),
        'team_schedule':team_schedule,'baseline_snapshot':baseline,'baseline_blockers':blockers,
        'engine_sha256':hashlib.sha256(Path(__file__).with_name('education_agent.py').read_bytes()).hexdigest(),
        'results':results,'counts':counts,'api':{'calls':0,'cost_usd':0},
        'human_exception_rate':None,'human_seconds':None,
        'limitations':['현재 저장 자료에 인위적으로 오류를 주입한 코드 검증이며 실제 회사의 발생 빈도·처리율이 아님',
                      '규칙 실행·게시 저장만 검사하며 실제 LLM 서술 품질·외부 게시·승인권한은 검증하지 않음',
                      '각 사례는 메모리 DB에서 실행하며 실제 게시판·실행 이력·실측 비교에 합산하지 않음']}
    init_verifications(store)
    with store.db:store.db.execute('INSERT INTO education_verifications VALUES (?,?,?,?)',
        (value['verification_id'],store.run_id,TASK_ID,json.dumps(value,ensure_ascii=False,allow_nan=False)))
    return value
