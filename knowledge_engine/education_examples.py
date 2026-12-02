"""Synthetic comparison examples, stored separately from executions and real observations."""
from copy import deepcopy
import json
from .education_agent import TASK_ID
from .education_reporting import comparison, projection
from .storage import now

EXAMPLES=[
    {'id':'improved','title':'A · 시간·비용 개선, 정확도 유지',
     'description':'검토 시간을 포함해 사람 활동 시간이 줄고 품질이 유지된다고 가정한 예시',
     'values':{'manual_seconds':900,'ai_human_seconds':180,'manual_cost_krw':5000,'ai_cost_krw':1200,
        'manual_reviewed_items':20,'manual_correct_items':19,'reviewed_items':20,'correct_items':19,
        'manual_exception_cases':4,'manual_handled_exceptions':3,'ai_exception_cases':4,'ai_handled_exceptions':3}},
    {'id':'quality_drop','title':'B · 빠르지만 정확도·예외 처리 저하',
     'description':'시간·비용만 보면 좋아도 검수 품질이 떨어지는 경우',
     'values':{'manual_seconds':900,'ai_human_seconds':120,'manual_cost_krw':5000,'ai_cost_krw':800,
        'manual_reviewed_items':20,'manual_correct_items':19,'reviewed_items':20,'correct_items':15,
        'manual_exception_cases':4,'manual_handled_exceptions':3,'ai_exception_cases':4,'ai_handled_exceptions':1}},
    {'id':'review_overhead','title':'C · 검토·수정 부담과 비용 증가',
     'description':'자동화 결과를 고치는 데 시간이 더 들어 전체 효과가 나빠지는 경우',
     'values':{'manual_seconds':600,'ai_human_seconds':900,'manual_cost_krw':2000,'ai_cost_krw':4500,
        'manual_reviewed_items':20,'manual_correct_items':19,'reviewed_items':20,'correct_items':19,
        'manual_exception_cases':4,'manual_handled_exceptions':3,'ai_exception_cases':4,'ai_handled_exceptions':3}},
    {'id':'incomplete','title':'D · 시간만 있고 비용·검수 결과 미측정',
     'description':'일부 값만 확보했을 때 미측정을 0으로 채우지 않는 예시',
     'values':{'manual_seconds':600,'ai_human_seconds':120}},
]
VERSION='education-examples-v1'
DISCLAIMER='모든 사람 시간·비용·검수 건수는 비교 기능 설명을 위한 가상 수치입니다. 실제 사람·AI 수행 관측 또는 회사 절감 실적이 아닙니다.'


def init_examples(store):
    store.db.execute('''CREATE TABLE IF NOT EXISTS education_examples(
        run TEXT,task TEXT,example_id TEXT,value TEXT NOT NULL,PRIMARY KEY(run,task,example_id))''')
    store.db.commit()


def seed_examples(store):
    """Idempotent fixtures; never insert synthetic observations into real measurement tables."""
    init_examples(store)
    with store.db:
        for example in EXAMPLES:
            identity=VERSION+':'+example['id']
            value={**deepcopy(example),'example_id':identity,'kind':'synthetic_example','created_at':now(),
                   'disclaimer':DISCLAIMER,'scope':'공지 1건: 동일 입력·산출물·검수 기준이라고 가정',
                   'human_performed':False,'company_observation':False}
            store.db.execute('INSERT OR IGNORE INTO education_examples VALUES (?,?,?,?)',
                             (store.run_id,TASK_ID,identity,json.dumps(value,ensure_ascii=False,allow_nan=False)))
    return load_examples(store)


def load_examples(store):
    init_examples(store)
    return sorted([json.loads(row[0]) for row in store.db.execute(
        'SELECT value FROM education_examples WHERE run=? AND task=? ORDER BY example_id',(store.run_id,TASK_ID))],key=lambda example:example['title'])


def example_report(example,annual_runs=None,annual_hours_per_person=None):
    identity=example['example_id']
    record={'execution_id':identity,'demo':True,'status':'READY','elapsed_seconds':None,
        'input_snapshot':{'demo':True},'kind':'synthetic_example',
        'status_basis':'비교 계산을 위해 완료 상태를 가정. 실제 공지를 실행한 기록이 아님.',
        'api':{'calls':None,'cost_usd':None,'basis':'API 사용량 미측정'}}
    observation={'measurement_id':identity+':observation','execution_id':identity,
        'values':deepcopy(example['values']),'note':DISCLAIMER,'scope':example['scope'],
        'same_scope_confirmed':True,'scope_confirmation_basis':'동일 조건이라는 가정. 사람이 실측 확인한 사실이 아님.',
        'kind':'synthetic_example'}
    compared=comparison(record,observation)
    return {'kind':'synthetic_example','disclaimer':DISCLAIMER,'example_id':identity,'title':example['title'],
        'human_performed':False,'company_observation':False,'comparison':compared,
        'projection':projection(compared,annual_runs,annual_hours_per_person),
        'hypothetical_observation':observation,'hypothetical_execution':record,
        'interpretation':interpret(compared)}


def interpret(compared):
    metrics=compared['metrics'];notes=[]
    if metrics['accuracy_delta_pp'] is not None and metrics['accuracy_delta_pp']<0:
        notes.append('정확률이 낮아지는 예시입니다. 시간·비용 감소만으로 도입 판단을 내릴 수 없습니다.')
    if metrics['exception_delta_pp'] is not None and metrics['exception_delta_pp']<0:
        notes.append('예외 처리 성공률이 낮아지는 예시입니다. 보류·복구와 사람 검토 절차를 확인해야 합니다.')
    if metrics['human_seconds_saved'] is not None and metrics['human_seconds_saved']<0:
        notes.append('검토·수정을 포함한 사람 활동 시간이 증가합니다. 절감값을 0으로 바꾸지 않습니다.')
    if metrics['cost_saved_krw'] is not None and metrics['cost_saved_krw']<0:
        notes.append('총비용이 증가하는 예시입니다. 자동화 범위나 검토 부담을 다시 살펴볼 수 있습니다.')
    if any(metrics[key] is None for key in ('human_seconds_saved','cost_saved_krw','accuracy_delta_pp','exception_delta_pp')):
        notes.append('일부 항목이 미측정입니다. 확보한 항목만 계산하며 전체 경제성·품질 판단은 보류합니다.')
    return notes or ['가상 조건에서 사람 활동 시간·비용이 감소하고 정확률과 예외 처리율이 유지됩니다. 실제 도입 효과는 별도 실측이 필요합니다.']
