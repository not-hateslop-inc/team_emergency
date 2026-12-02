"""Traceable outcomes and API-ledger summaries, without invented scores or FX rates."""
from copy import deepcopy
from datetime import datetime
from html import escape
import json
import math
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo
from .education_agent import TASK_ID,LABELS

PURPOSE='education_notice_draft'


def valid_number(value):
    return isinstance(value,(int,float)) and not isinstance(value,bool) and math.isfinite(value) and value>=0


def summarize_cost_items(items):
    known=[item['cost_usd'] for item in items if valid_number(item.get('cost_usd')) and not item.get('conflict')]
    unknown=sum(not valid_number(item.get('cost_usd')) or bool(item.get('conflict')) for item in items)
    return {'requests':len(items),'known_cost_usd':sum(known),'total_cost_usd':None if unknown else sum(known),
        'unknown_requests':unknown,'reserved_cost_usd':sum(item['reserved_cost_usd'] for item in items if valid_number(item.get('reserved_cost_usd'))),
        'unknown_reservations':sum(not valid_number(item.get('reserved_cost_usd')) for item in items),
        'items':items,'basis':'기존 요금표의 로컬 추정치. 예약액은 청구액이 아니며 미확정 비용을 0으로 바꾸지 않음'}


def generation_ledger(events):
    grouped={};pending=[]
    for index,event in enumerate(events):
        kind=event['kind'];value=event.get('value',{})
        if not isinstance(value,dict) or (value.get('purpose')!=PURPOSE and not value.get('education_draft_id')):continue
        if kind not in ('api_attempt','api_usage','api_error'):continue
        identity=value.get('attempt_id')
        if not identity:
            if kind=='api_attempt':identity='legacy-attempt:'+str(index);pending.append(identity)
            elif pending:identity=pending[0]
            else:identity='unmatched-event:'+str(index)
        item=grouped.setdefault(identity,{'request_id':identity,'draft_id':value.get('education_draft_id'),
            'cost_usd':None,'reserved_cost_usd':None,'status':'UNKNOWN','conflict':False})
        if value.get('education_draft_id'):
            if item['draft_id'] and item['draft_id']!=value['education_draft_id']:item['conflict']=True
            item['draft_id']=value['education_draft_id']
        if kind=='api_attempt':
            reserve=value.get('reserved_cost_usd')
            if 'attempt_seen' in item and item.get('reserved_cost_usd')!=reserve:item['conflict']=True
            item.update(attempt_seen=True,reserved_cost_usd=reserve)
        elif kind=='api_usage':
            cost=value.get('estimated_cost_usd')
            if item.get('response_seen') and item['cost_usd']!=cost:item['conflict']=True
            item.update(response_seen=True,cost_usd=cost,status='RESPONSE_RECORDED')
            if identity in pending:pending.remove(identity)
        elif item['status']!='RESPONSE_RECORDED':
            item['status']='FAILED_OR_UNKNOWN'
            if identity in pending:pending.remove(identity)
    return summarize_cost_items(list(grouped.values()))


def task_cost_summary(store):
    events=[]
    for rowid,kind,raw in store.db.execute('SELECT rowid,kind,value FROM events WHERE run=? AND kind IN (?,?,?) ORDER BY rowid',
            (store.run_id,'api_attempt','api_usage','api_error')):
        try:value=json.loads(raw)
        except (ValueError,TypeError):
            if PURPOSE not in raw:continue
            value={'purpose':PURPOSE,'attempt_id':'damaged:'+str(rowid)}
        events.append({'kind':kind,'value':value})
    result=generation_ledger(events)
    result.update(scope='현재 Run의 교육 공지 모델 초안 생성 API. 수집·업무 정의 분석·원화 총비용 제외',
                  source='api_attempt / api_usage 원장 (초안·게시 참조를 반복 합산하지 않음)')
    # Publication is local today; surface unexpected nonzero/missing costs rather than hide them.
    publication={}
    exists=store.db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='education_executions'").fetchone()
    if exists:
        for raw, in store.db.execute('SELECT value FROM education_executions WHERE run=? AND task=?',(store.run_id,TASK_ID)):
            record=json.loads(raw);publication[record['execution_id']]=record.get('api',{})
    result['publication']={'executions':len(publication),
        'known_cost_usd':sum(api['cost_usd'] for api in publication.values() if valid_number(api.get('cost_usd'))),
        'unknown_executions':sum(not valid_number(api.get('cost_usd')) for api in publication.values()),
        'scope':'로컬 게시 단계만. generation_api 참조를 다시 합산하지 않음'}
    publication=result['publication']
    known=result['known_cost_usd']+publication['known_cost_usd']
    result['combined']={'known_cost_usd':known,'unknown_items':result['unknown_requests']+publication['unknown_executions'],
        'total_cost_usd':None if result['unknown_requests'] or publication['unknown_executions'] else known,
        'scope':'교육 공지 생성+게시 API만 포함. 수집·정의 분석·인건비·원화 총비용 제외'}
    return result


def linked_cost(record):
    items=[]
    api=record.get('api',{})
    items.append({'request_id':'publication:'+record['execution_id'],'cost_usd':api.get('cost_usd'),
                  'reserved_cost_usd':0,'component':'게시 단계'})
    if record.get('draft_id'):
        generated=record.get('generation_api') or {}
        items.append({'request_id':'draft:'+record['draft_id'],'draft_id':record['draft_id'],
            'cost_usd':generated.get('cost_usd'),'reserved_cost_usd':generated.get('reserved_cost_usd'),
            'component':'연결된 초안 생성(이 실행의 참조, 전체 합산 시 초안 ID 중복 제거)'})
    result=summarize_cost_items(items)
    result['components_count']=result.pop('requests')
    result['scope']='선택한 게시 실행과 연결된 초안 생성. 서로 다른 실행의 이 값을 단순 합산하지 않음'
    return result


def outcome_summary(record,observation,compared):
    observation=observation or {};metrics=compared['metrics'];snapshot=record.get('input_snapshot',{})
    input_kind='합성 입력' if record.get('demo') else '저장 자료 + 팀 시연시간' if snapshot.get('team_schedule') else '원문 저장 자료' if snapshot else '입력 근거 확인 필요'
    kind=observation.get('kind','user_reported') if observation else 'unmeasured'
    origin={'synthetic_example':'합성 예시 수치','paired_pilot':'버튼 구간 측정 + 사용자 검수',
            'user_reported':'사용자 입력 관측(독립 검증 전)','unmeasured':'아직 관측 없음'}.get(kind,'관측 종류 확인 필요')
    missing=[label for key,label in [('human_seconds_saved','사람 활동 시간 비교'),('cost_saved_krw','동일 범위 원화 총비용 비교'),
              ('accuracy_delta_pp','양쪽 산출물의 동일 기준 검수'),('exception_delta_pp','양쪽 예외 처리 검증')] if metrics.get(key) is None]
    findings=[]
    for key,label in [('accuracy_delta_pp','정확률'),('exception_delta_pp','예외 처리 성공률')]:
        if metrics.get(key) is not None and metrics[key]<0:findings.append(label+'이 낮아졌습니다')
    for key,label in [('human_seconds_saved','사람 활동 시간'),('cost_saved_krw','총비용')]:
        if metrics.get(key) is not None and metrics[key]<0:findings.append(label+'이 증가했습니다')
    if not compared['comparable']:code,label='WAITING','비교 보류'
    elif any(metrics.get(key) is not None and metrics[key]<0 for key in ('accuracy_delta_pp','exception_delta_pp')):
        code,label='QUALITY_REGRESSION','이번 관측에서 품질 저하'
    elif findings:code,label='HIGHER_EFFORT_OR_COST','이번 관측에서 시간·비용 부담 증가'
    elif missing:code,label='PARTIAL','일부 항목만 비교 가능'
    elif all(metrics.get(key)==0 for key in ('human_seconds_saved','cost_saved_krw','accuracy_delta_pp','exception_delta_pp')):
        code,label='NO_CHANGE','이번 관측에서 차이 없음'
    else:code,label='OBSERVED_IMPROVEMENT','이번 관측에서 개선·유지'
    limitations=['관측 1건의 기술적 요약이며 도입 승인·전사 절감 효과·감축 인원 판정이 아님',
                 '검수와 동일 범위 확인은 사용자 입력이며 독립 평가 또는 사용자 인증이 아님']
    if kind=='synthetic_example':limitations.insert(0,'합성 수치이므로 실제 성과로 사용하지 않음')
    if snapshot.get('team_schedule'):limitations.append('교육 시각은 팀 시연 설정이며 원문 공식 시각을 확인한 것이 아님')
    if observation.get('prior_viewed_automated_notice'):limitations.append('자동화 공지를 미리 본 이력이 있어 학습 효과가 있을 수 있음')
    if record.get('draft_id') and any(v.get('active_seconds') is None for v in record.get('human_interventions',[])):
        limitations.append('초안의 사전 검토·승인 활동 시간은 별도 미측정일 수 있어 전 과정 절감으로 해석하지 않음')
    actions=list(compared.get('reasons',[]))+['추가 확인: '+value for value in missing]
    if findings:actions.append('오류·검토 부담의 원인을 확인한 뒤 같은 조건으로 다시 측정')
    return {'code':code,'label':label,'input_basis':input_kind,'observation_basis':origin,
            'missing':missing,'findings':findings,'next_actions':list(dict.fromkeys(actions)),
            'limitations':limitations,'adoption_decision':'확인 필요','headcount_reduction':None}


def display_number(value,unit=''):
    if value is None:return '미측정'
    if value!=0 and abs(value)<.0001:return f'{value:.8g}'+unit
    return f'{value:,.4f}'.rstrip('0').rstrip('.')+unit


def report_html(report):
    """Offline, escaped, self-contained report for non-developer reviewers."""
    record=report['execution_snapshot'];observation=report['measurement_snapshot'];compared=report['comparison']
    summary=report.get('outcome_summary') or outcome_summary(record,observation,compared)
    estimated=report['projection'];cost=report.get('linked_api_cost') or linked_cost(record)
    def h(value):return escape(str(value),quote=True)
    def table(rows):return '<table><tbody>'+''.join('<tr><th scope="row">'+h(label)+'</th><td>'+h(value)+'</td></tr>' for label,value in rows)+'</tbody></table>'
    def bullets(values):return '<ul>'+''.join('<li>'+h(value)+'</li>' for value in values)+'</ul>'
    created=report.get('created_at','')
    try:created=datetime.fromisoformat(created).astimezone(ZoneInfo('Asia/Seoul')).strftime('%Y-%m-%d %H:%M:%S KST')
    except (ValueError,TypeError):pass
    metrics=compared['metrics']
    rows=[('사람 활동 시간 차이(기존-AI)',display_number(metrics.get('human_seconds_saved'),'초')),
          ('원화 총비용 차이(기존-AI)',display_number(metrics.get('cost_saved_krw'),'원')),
          ('정확률 차이(AI-기존)',display_number(metrics.get('accuracy_delta_pp'),'%p')),
          ('예외 처리율 차이(AI-기존)',display_number(metrics.get('exception_delta_pp'),'%p'))]
    facts=[];sources={}
    for field,items in record.get('input_snapshot',{}).get('fields',{}).items():
        facts.append((LABELS.get(field,field),'\n'.join(dict.fromkeys(item['value']+(' ~ '+item['end'] if field=='schedule' else '') for item in items)) or '확인 필요'))
        for item in items:
            for evidence in item.get('evidence',[]):sources[(evidence['source_id'],evidence['location'])]=evidence
    links=[]
    for evidence in sources.values():
        url=evidence.get('url','')
        try:parts=urlsplit(url)
        except ValueError:parts=urlsplit('')
        label=evidence.get('title','')+' · '+evidence['source_id']+' · '+evidence['location']
        anchor='<a href="'+h(url)+'" rel="noopener noreferrer">'+h(label)+'</a>' if parts.scheme in ('http','https') and parts.netloc and parts.username is None else h(label)
        links.append('<li>'+anchor+'<blockquote>'+h(evidence.get('quote',''))+'</blockquote></li>')
    outputs=observation.get('pilot_snapshot',{})
    artifacts=''.join('<h3>'+h(label)+'</h3><pre>'+h(outputs[key])+'</pre>' for key,label in
        [('manual_body','수동 작성 산출물'),('automated_body','자동화 원래 산출물'),('reviewed_body','자동화 검토·수정 후 산출물')] if key in outputs)
    task_api=report.get('task_api_cost_snapshot')
    task_cost=table([('기록된 모델 요청',task_api['requests']),('알려진 추정 비용 소계',display_number(task_api['known_cost_usd'],' USD')),
        ('미확정 요청',task_api['unknown_requests']),('초안 생성 전체 추정 비용',display_number(task_api['total_cost_usd'],' USD')),('생성·게시 전체 추정 비용',display_number(task_api.get('combined',{}).get('total_cost_usd'),' USD'))]) if task_api else '<p>저장 당시 전체 API 집계 없음</p>'
    return '<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>업무 자동화 비교 보고서</title><style>body{font-family:system-ui,sans-serif;max-width:960px;margin:32px auto;padding:0 20px;line-height:1.65;color:#182328}table{width:100%;border-collapse:collapse;margin:12px 0}th,td{border:1px solid #ced8db;padding:9px;text-align:left;vertical-align:top;white-space:pre-wrap;overflow-wrap:anywhere}th{width:35%;background:#f0f6f5}pre,blockquote{white-space:pre-wrap;overflow-wrap:anywhere;background:#f5f7f7;padding:12px}h1,h2{color:#006b60}.notice{padding:16px;background:#fff3d0;border-radius:8px}@media print{body{margin:0;max-width:none}table,pre{break-inside:avoid}}</style></head><body>'+\
        '<h1>업무 자동화 비교·잔존 업무 보고서</h1><p>'+h(created)+'</p><p class="notice">'+h(summary['label'])+' · '+h(summary['input_basis'])+' / '+h(summary['observation_basis'])+'</p>'+\
        '<h2>비교 범위와 이번 관측</h2>'+table([('대상 활동','회차별 실습 준비 및 참가자 공지'),('비교 범위',compared.get('scope','확인 필요')),('실행 ID',record['execution_id']),('실측 근거 메모',observation.get('note',''))])+table(rows)+bullets(summary['findings'])+\
        '<h2>판단에 필요한 다음 확인</h2>'+bullets(summary['next_actions'] or ['동일 조건의 반복 관측과 담당자 검토가 필요합니다'])+bullets(summary['limitations'])+\
        '<h2>연결된 실행의 API 추정 비용</h2>'+table([('알려진 비용 소계',display_number(cost['known_cost_usd'],' USD')),('미확정 비용 항목',cost['unknown_requests']),('연결된 전체 비용',display_number(cost['total_cost_usd'],' USD'))])+\
        '<p>게시와 초안 생성은 구분합니다. 원화 총비용에 이 API 비용을 다시 더하거나 임의 환율로 환산하지 않습니다.</p><h2>교육 자동화 API 원장 스냅샷</h2>'+task_cost+\
        '<p>현재 Run의 교육 공지 초안 API만 포함합니다. 수집·업무 정의 분석 비용과 원화 총비용은 제외하며 제공자의 청구서가 아닙니다.</p>'+\
        '<h2>조건부 잔존 업무·효과</h2>'+table([('연간 업무 횟수 가정',estimated['assumptions']['annual_runs'] if estimated['assumptions']['annual_runs'] is not None else '미입력'),('1인 연간 가용 시간 가정',display_number(estimated['assumptions']['annual_hours_per_person'],'시간')),('연간 잔존 사람 업무시간',display_number(estimated.get('residual_annual_hours'),'시간')),('연간 사람 업무시간 차이',display_number(estimated.get('annual_hours_saved'),'시간')),('연간 비용 차이',display_number(estimated.get('annual_cost_saved_krw'),'원')),('업무량 환산 인력 차이',display_number(estimated.get('workload_fte_difference'),' FTE')),('실제 감축 인원','확인 필요')])+bullets(estimated['residual_work'])+bullets(estimated['limitations'])+\
        '<h2>고정된 입력과 출처</h2>'+table(facts)+'<ul>'+''.join(links)+'</ul>'+artifacts+'</body></html>'
