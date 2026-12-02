"""Persistent paired human observations with server interval timers and user review."""
from copy import deepcopy
from datetime import datetime
import json
import uuid
from .education_agent import TASK_ID,init_tables,measurement_record
from .storage import now

SCOPE='공지 1건: 정리된 동일 입력으로 수동 작성·자체 검수 대 자동화 결과 검토·수정. 자료 수집·재게시 시간 제외'
RUBRIC=[('session','대상 회차가 맞음'),('date','교육 날짜가 맞음'),('time','교육 시각과 팀 설정 여부가 정확히 표시됨'),
        ('preparation','필요한 준비물이 포함됨'),('practice','회차별 실습 경로·링크가 맞음'),
        ('submission','제출 방법이 맞음'),('evidence','출처 링크·위치가 포함됨'),('mixed','다른 회차 내용이 혼입되지 않음')]
STAGES={'MANUAL_READY':'수동 작성 대기','MANUAL_RUNNING':'수동 작성 측정 중','MANUAL_PAUSED':'수동 작성 일시정지',
        'MANUAL_DONE':'자동화 검토 대기','REVIEW_RUNNING':'자동화 검토 측정 중','REVIEW_PAUSED':'자동화 검토 일시정지',
        'CHECKING':'양쪽 산출물 검수 대기','COMPLETED':'실측 기록 저장 완료'}


def init_pilots(store):
    init_tables(store)
    store.db.execute('CREATE TABLE IF NOT EXISTS education_pilots(id TEXT PRIMARY KEY,run TEXT,task TEXT,value TEXT NOT NULL)')
    store.db.commit()


def execution(store,identity):
    row=store.db.execute('SELECT value FROM education_executions WHERE execution_id=? AND run=? AND task=?',
                         (identity,store.run_id,TASK_ID)).fetchone()
    if not row:raise ValueError('해당 Run의 실행 기록 없음')
    record=json.loads(row[0])
    if record['status']!='READY' or record.get('reused_post') or record['demo']:
        raise ValueError('전체 합성 입력·보류·실패·기존 공지 재사용 실행은 실제 비교 실험에서 제외합니다')
    return record


def list_pilots(store):
    init_pilots(store)
    return [json.loads(row[0]) for row in store.db.execute(
        'SELECT value FROM education_pilots WHERE run=? AND task=? ORDER BY rowid DESC',(store.run_id,TASK_ID))]


def create_pilot(store,execution_id,participant,prior_viewed=False):
    if not isinstance(participant,str) or not 1<=len(participant.strip())<=80:raise ValueError('수행자 구분 이름을 1~80자로 입력하세요')
    if not isinstance(prior_viewed,bool):raise ValueError('사전 열람 여부 오류')
    init_pilots(store);record=execution(store,execution_id)
    row=store.db.execute('SELECT value FROM education_board WHERE post_id=? AND run=? AND task=?',
                        (record['post_id'],store.run_id,TASK_ID)).fetchone()
    if not row:raise ValueError('저장된 공지 없음')
    post=json.loads(row[0])
    if post['input_snapshot']!=record['input_snapshot']:raise ValueError('실행과 공지 입력이 다릅니다')
    value={'pilot_id':uuid.uuid4().hex,'run_id':store.run_id,'task_id':TASK_ID,'execution_id':execution_id,
        'created_at':now(),'version':0,'stage':'MANUAL_READY','kind':'paired_pilot','participant':participant.strip(),
        'actor_verified':False,'prior_viewed_automated_notice':prior_viewed,'scope':SCOPE,
        'execution_snapshot':deepcopy(record),'input_snapshot':deepcopy(record['input_snapshot']),
        'automated_body':post['body'],'manual_body':'','reviewed_body':'','checks':{},'measurement_id':None,
        'timers':{phase:{'seconds':0.0,'running_since':None,'segments':[]} for phase in ('manual','review')},
        'events':[],'limitations':['버튼 구간의 서버 경과시간이며 실제 사람 활동을 자동 관찰한 값은 아님',
                                  '동일 사람이 연속 수행하면 학습 효과가 있을 수 있음',
                                  '자료 수집·외부 게시·독립 평가자의 검수 시간은 제외']}
    with store.db:store.db.execute('INSERT INTO education_pilots VALUES (?,?,?,?)',
        (value['pilot_id'],store.run_id,TASK_ID,json.dumps(value,ensure_ascii=False,allow_nan=False)))
    return value


def stop_interval(timer,at):
    if timer['running_since'] is None:raise ValueError('진행 중인 타이머 없음')
    seconds=(datetime.fromisoformat(at)-datetime.fromisoformat(timer['running_since'])).total_seconds()
    if seconds<0:raise ValueError('서버 시각이 역전됐습니다. 측정 시간을 확인하세요')
    timer['segments'].append({'started_at':timer['running_since'],'finished_at':at,'seconds':seconds})
    timer['seconds']=round(timer['seconds']+seconds,6);timer['running_since']=None


def check_body(body):
    if not isinstance(body,str) or not 1<=len(body.strip())<=20000:raise ValueError('공지 내용을 1~20,000자로 입력하세요')
    return body.strip()


def update_pilot(store,pilot_id,version,action,*,body='',checks=None,confirmed=False,note='',costs=None):
    init_pilots(store)
    with store.db:
        store.db.execute('BEGIN IMMEDIATE')
        row=store.db.execute('SELECT value FROM education_pilots WHERE id=? AND run=? AND task=?',
                            (pilot_id,store.run_id,TASK_ID)).fetchone()
        if not row:raise ValueError('해당 Run의 비교 실험 없음')
        value=json.loads(row[0]);stage=value['stage'];at=now()
        if action=='finalize' and stage=='COMPLETED':return value
        if version!=value['version']:raise ValueError('다른 요청이 실험을 변경했습니다. 새로고침 후 다시 진행하세요')
        if action in ('manual_start','review_start'):
            phase='manual' if action=='manual_start' else 'review'
            if stage!=('MANUAL_READY' if phase=='manual' else 'MANUAL_DONE'):raise ValueError('현재 단계에서는 측정을 시작할 수 없습니다')
            value['timers'][phase]['running_since']=at
            value['stage']='MANUAL_RUNNING' if phase=='manual' else 'REVIEW_RUNNING'
        elif action=='save_draft':
            if stage not in ('MANUAL_RUNNING','MANUAL_PAUSED','REVIEW_RUNNING','REVIEW_PAUSED'):raise ValueError('현재 단계에서는 임시저장할 수 없습니다')
            if not isinstance(body,str) or len(body)>20000:raise ValueError('공지 내용은 20,000자 이하여야 합니다')
            value['manual_body' if stage.startswith('MANUAL_') else 'reviewed_body']=body
        elif action in ('pause','resume'):
            phase='manual' if stage.startswith('MANUAL_') else 'review'
            running='MANUAL_RUNNING' if phase=='manual' else 'REVIEW_RUNNING'
            paused='MANUAL_PAUSED' if phase=='manual' else 'REVIEW_PAUSED'
            if action=='pause' and stage==running:
                if not isinstance(body,str) or len(body)>20000:raise ValueError('공지 내용은 20,000자 이하여야 합니다')
                value['manual_body' if phase=='manual' else 'reviewed_body']=body
                stop_interval(value['timers'][phase],at);value['stage']=paused
            elif action=='resume' and stage==paused:
                value['timers'][phase]['running_since']=at;value['stage']=running
            else:raise ValueError('현재 단계에서는 일시정지·재개할 수 없습니다')
        elif action in ('manual_finish','review_finish'):
            phase='manual' if action=='manual_finish' else 'review'
            allowed=('MANUAL_RUNNING','MANUAL_PAUSED') if phase=='manual' else ('REVIEW_RUNNING','REVIEW_PAUSED')
            if stage not in allowed:raise ValueError('완료할 측정 구간이 아닙니다')
            text=check_body(body)
            if value['timers'][phase]['running_since'] is not None:stop_interval(value['timers'][phase],at)
            value['manual_body' if phase=='manual' else 'reviewed_body']=text
            value['stage']='MANUAL_DONE' if phase=='manual' else 'CHECKING'
        elif action=='finalize':
            if stage!='CHECKING':raise ValueError('수동 작성과 자동화 검토를 먼저 완료하세요')
            if confirmed is not True:raise ValueError('작업 구간 시간·동일 범위 측정 확인이 필요합니다')
            if not isinstance(note,str) or not note.strip():raise ValueError('측정 방법·중단·검수 메모를 입력하세요')
            expected={key for key,_ in RUBRIC}
            if not isinstance(checks,dict) or set(checks)!={'manual','ai'} or any(
                not isinstance(checks[k],dict) or set(checks[k])!=expected or any(type(v) is not bool for v in checks[k].values())
                for k in ('manual','ai')):raise ValueError('양쪽 결과의 8개 검수 항목을 모두 확인하세요')
            costs=costs or {}
            if not isinstance(costs,dict) or set(costs)-{'manual_cost_krw','ai_cost_krw'}:raise ValueError('허용되지 않은 비용 항목')
            values={'manual_seconds':value['timers']['manual']['seconds'],
                'ai_human_seconds':value['timers']['review']['seconds'],
                'manual_reviewed_items':len(RUBRIC),'manual_correct_items':sum(checks['manual'].values()),
                'reviewed_items':len(RUBRIC),'correct_items':sum(checks['ai'].values()),**costs}
            measured=measurement_record(store,value['execution_id'],values,
                '실제 비교 실험 '+pilot_id+' · 수행자 '+value['participant']+' · '+note.strip(),
                scope=SCOPE,same_scope_confirmed=True)
            measured.update(kind='paired_pilot',pilot_id=pilot_id,
                basis='버튼 구간 서버 경과시간·사용자 확인 및 검수 (독립 검증 전)',
                timing_confirmed_by_user=True,actor_verified=False,
                prior_viewed_automated_notice=value['prior_viewed_automated_notice'],
                pilot_snapshot={k:deepcopy(value[k]) for k in ('pilot_id','participant','scope','input_snapshot',
                    'manual_body','automated_body','reviewed_body','timers','limitations')},checks=deepcopy(checks))
            store.db.execute('INSERT INTO education_measurements VALUES (?,?,?)',
                (measured['measurement_id'],value['execution_id'],json.dumps(measured,ensure_ascii=False,allow_nan=False)))
            value.update(stage='COMPLETED',measurement_id=measured['measurement_id'],checks=deepcopy(checks),
                         note=note.strip(),timing_confirmed_by_user=True)
        else:raise ValueError('지원하지 않는 비교 실험 작업')
        value['version']+=1;value['events'].append({'at':at,'action':action,'actor_verified':False})
        store.db.execute('UPDATE education_pilots SET value=? WHERE id=? AND run=? AND task=?',
            (json.dumps(value,ensure_ascii=False,allow_nan=False),pilot_id,store.run_id,TASK_ID))
    return value
