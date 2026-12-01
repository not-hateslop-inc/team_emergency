"""Generate the handoff from persisted evidence, without network or paid calls."""
from collections import Counter,defaultdict
from datetime import datetime,timezone
import hashlib,json,shutil,sqlite3,sys
from pathlib import Path
import xml.etree.ElementTree as ET
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from config import ROOT,Settings
from knowledge_engine.storage import Store,atomic_json,now
from knowledge_engine.schemas import TASK_FIELDS
from knowledge_engine.analysis import validate_tasks,analysis_chunks,document_analysis_spec
from knowledge_engine.requests_control import RequestController
from knowledge_engine.connector_status import connector_status

RUN='20261127T023017_c616a71e'

def profile(store):
    from knowledge_engine.costs import usage_cost
    prices=json.loads(Settings().path('MODEL_PRICING_PATH','./config/model_pricing.json').read_text(encoding='utf-8'))['models']
    state=store.load_run();events=store.events();attempts=[e for e in events if e['kind']=='api_attempt']
    usage=[e for e in events if e['kind']=='api_usage'];purposes=defaultdict(lambda:dict(attempts=0,responses=0,input_tokens=0,output_tokens=0,reasoning_tokens=0,seconds=0,estimated_usd=0))
    for e in attempts:purposes[e['value']['purpose']]['attempts']+=1
    for e in usage:
        v=e['value'];p=purposes[v['purpose']];p['responses']+=1
        for key in ('input_tokens','output_tokens','reasoning_tokens'):p[key]+=v.get(key,0)
        p['seconds']+=v.get('elapsed_seconds',v.get('seconds',0));p['estimated_usd']+=usage_cost(v,prices[v['model']])[0]
    from knowledge_engine.providers import UsageTracker
    reported_original_usage=dict(state.get('usage',{}))
    UsageTracker(Settings(),store,state)
    documents=store.documents();checks=validate_tasks(state['tasks'],documents)
    return {'run_id':store.run_id,'summary':state.get('usage',{}),'historical_original_usage':reported_original_usage,'by_purpose':dict(purposes),
        'sources':[{'source_id':d.source_id,'content_hash':d.content_hash} for d in documents],
        'models':state.get('models'),
        'eight_field_tasks':sum(all(f in t for f in TASK_FIELDS) for t in state['tasks']),
        'quote_issues':sum(len(f['issues']) for c in checks for f in c['fields'].values()),
        'metadata_issues':sum(len(c['metadata_issues']) for c in checks),
        'response_usage_events':len(usage),'attempt_events':len(attempts),'structured_errors':len(store.events('structured_error')),
        'api_errors':len(store.events('api_error')),'tasks':len(state['tasks']),
        'reviews':dict(Counter(r['verdict'] for r in state['reviews'].values()))}

def main():
    s=Settings();store=Store(s,RUN);state=store.load_run();docs=store.documents();events=store.events()
    out=ROOT/'outputs';runout=out/RUN;base=json.loads((out/'baseline_audit.json').read_text(encoding='utf-8'))
    backup=ROOT/'data/backups/20261127T030459Z';baseline=sqlite3.connect(backup/'knowledge.db')
    preserved=0;original=0;current={d.source_id:d for d in docs}
    for sid,value in baseline.execute('SELECT id,value FROM sources WHERE run=?',(RUN,)):
        old=json.loads(value)
        if old['access_status']!='FETCHED':continue
        original+=1
        versions=[json.loads(v)['raw_content'] for v, in store.db.execute('SELECT value FROM source_versions WHERE run=? AND id=?',(RUN,sid))]
        preserved+=bool((sid in current and current[sid].raw_content==old['raw_content']) or old['raw_content'] in versions)
    credentials={k:hashlib.sha256(s.get(k).encode()).hexdigest()==v for k,v in base['credential_fingerprints'].items()}
    original_tests={p.name:p.read_bytes()==(ROOT/'tests'/p.name).read_bytes() for p in (backup/'tests').glob('*.py')}
    coverage=json.loads((runout/'coverage_report.json').read_text(encoding='utf-8'))['data']
    controller=RequestController(s,store);services=controller.snapshot()
    atomic_json(out/'request_diagnostics.json',{'run_id':RUN,'services':services,'scope':'Global controller counters since implementation; not historical baseline HTTP totals',
        'browser_metrics':store.events('browser_metrics')})
    atomic_json(out/'connector_status.json',{'run_id':RUN,'data':connector_status(s,store,controller)})
    tests=ET.parse(out/'test_results_improved.xml').getroot().find('testsuite').attrib
    ui=json.loads((out/'ui_validation_improved.json').read_text(encoding='utf-8'))
    checks=validate_tasks(state['tasks'],docs);quote_issues=sum(len(f['issues']) for c in checks for f in c['fields'].values())
    meta_issues=sum(len(c['metadata_issues']) for c in checks)
    block=state.get('budget_block')
    budget_active=bool(block and all(s.number(key)<=value for key,value in block['approved_limits'].items()))
    comparisons={'legacy_one_source':profile(Store(s,'20261127T024548_b4584ffa')),
        'improved_one_source':profile(Store(s,'20261127T032103_7198d4ae')),'current_company_run':profile(store)}
    replay=json.loads((out/'retrieval_replay.json').read_text(encoding='utf-8'))
    known={d.source_id for d in docs}|{__import__('knowledge_engine.security',fromlist=['source_key']).source_key(i['url']) for i in state['queue']}
    fetched=[d for d in docs if d.access_status=='FETCHED'];databases=[d for d in fetched if d.document_type=='database']
    records={r['id'].replace('-','') for d in databases for r in d.metadata.get('database_records',[])}
    record_bodies=sum('notion_'+rid in current and current['notion_'+rid].access_status=='FETCHED' for rid in records)
    chunks=[c for d in fetched if d.metadata.get('public') and not d.analysis_status.startswith('EXCLUDED') for c in analysis_chunks(d,s,state)]
    facts=[f for t in state['tasks'] for field in TASK_FIELDS for f in (t[field] if isinstance(t[field],list) else [t[field]])]
    summary={'generated_at':now(),'root_url':state['root_url'],'run_id':RUN,'status':state['status'],'phase':state['phase'],
        'known_resources':len(known),'fetched':len(fetched),'queue':len(state['queue']),
        'saved_budget_checkpoint_active':budget_active,
        'fetched_platforms':dict(Counter(d.platform for d in fetched)),
        'content_statuses':coverage['content']['statuses'],'analysis_statuses':dict(Counter(d.analysis_status for d in docs)),
        'eligible_current_chunks':len(chunks),'analyzed_current_chunks':sum(state['analyses'].get(c['chunk_id'],{}).get('fingerprint')==document_analysis_spec(c,s,state)[0] for c in chunks),
        'cached_synthesis_scope':state.get('cached_synthesis_scope'),
        'analysis_scope':state.get('analysis_scope'),'task_focus_scope':state.get('task_focus_scope'),
        'portfolio_refinement':state.get('task_portfolio_refinement'),
        'databases':len(databases),'observed_record_ids':len(records),'observed_record_bodies_fetched':record_bodies,
        'database_total_known':False,'whole_company_collection_verified':False,
        'references':dict(Counter(r.get('evidence_status','UNRESOLVED') for r in state['references'])),
        'semantic_tool_events':len(store.events('semantic_tool')),'tasks':len(state['tasks']),
        'unverified_zero_call_drafts':coverage['analysis'].get('unverified_zero_call_drafts',0),
        'task_candidate_decisions':dict(Counter(x['decision'] for x in state.get('task_candidate_reviews',{}).values())),
        'recovered_clustering_batches':len(store.events('clustering_cache_recovered')),
        'exact_analysis_reuse':store.events('exact_analysis_reuse'),
        'tasks_by_department':dict(Counter(t.get('department_name') or '미분류' for t in state['tasks'])),
        'task_types':dict(Counter(t['operational_status'] for t in state['tasks'])),
        'review_verdicts':dict(Counter(r['verdict'] for r in state['reviews'].values())),
        'eight_fields_present':bool(state['tasks']) and all(all(f in t for f in TASK_FIELDS) for t in state['tasks']),
        'fact_statuses':dict(Counter(f['status'] for f in facts)),
        'quote_issues':quote_issues,'metadata_issues':meta_issues,'credentials_unchanged':credentials,
        'original_tests_unchanged':original_tests,'original_raw_preserved':{'total':original,'preserved':preserved},
        'tests':tests,'ui_views':1,'ui_check_paths':len(ui),'ui_actions':['데이터 수집','정의된 업무 보기'],
        'ui_exceptions':sum(len(v['exceptions']) for v in ui),
        'usage':state.get('usage',{}),'resolved_limitations':state.get('resolved_limitations',[]),
        'limitations':state['limitations'],'api_profiles':comparisons}
    atomic_json(out/'improvement_summary.json',summary)
    atomic_json(out/'api_optimization_report.json',{'run_id':RUN,'generated_at':now(),
        'approved_token_ceiling':s.integer('MAX_TOTAL_TOKENS_PER_RUN'),'approved_cost_ceiling_usd':s.number('MAX_API_COST_USD_PER_RUN'),
        'usage':state.get('usage',{}),'model_settings_preserved':credentials,
        'recovered_clustering_batches':summary['recovered_clustering_batches'],'exact_text_reuse':summary['exact_analysis_reuse'],
        'collection_metadata_reuse':store.events('analysis_collection_metadata_reused'),
        'retrieval_replay':replay,'purpose_usage':comparisons['current_company_run']['by_purpose'],
        'inventory_input_validation':json.loads((out/'inventory_context_validation.json').read_text(encoding='utf-8')) if (out/'inventory_context_validation.json').exists() else None,
        'budget_resume_validation':json.loads((out/'budget_resume_validation.json').read_text(encoding='utf-8')) if (out/'budget_resume_validation.json').exists() else None,
        'cached_synthesis_result':json.loads((out/'cached_synthesis_result.json').read_text(encoding='utf-8')) if (out/'cached_synthesis_result.json').exists() else None,
        'policy':'No model/reasoning change. Keyword/graph first; embeddings on demand; successful analysis batches cached; exact duplicate citations rebased; changed inputs synthesized incrementally; billing quota needs explicit recheck.'})
    audit_rows=[
        ('Browser 생성','기존 매 문서 생성은 아님. 호스트 변경 시 재시작이 있었음','browser.py:_start / browser_metrics의 browser_creations'),
        ('Context 생성','Browser와 함께 재사용','browser.py:_start / context_creations'),
        ('동시 페이지','실제 브라우저 페이지 1개','browser.py:_start / page_creations; controller active_navigations'),
        ('방문과 HTTP','과거 HTTP 총횟수 미측정. 개선 후 따로 계측','request_diagnostics.json: navigations/network_requests/cache_hits'),
        ('필수 JS 반복','route로 native cache를 쓸 수 없어 공개 cacheable 정적 자산 캐시 추가','browser.py:_route,_cache_asset; asset cache misses만 외부 요청 시도로 계산'),
        ('route와 보안','DNS·host·method 검사를 보존','browser.py:_route; security.py:PinnedConnectionMixin'),
        ('자동 새로고침','자동 reload 루프 없음. 관찰 링크 클릭/정상 goto만 사용','browser.py:_fetch; rg reload 결과 없음'),
        ('URL/Page ID 중복','source_key로 통합하되 부모·View·모달 p= 식별을 보존','security.py:canonical,notion_id,ScopePolicy.grant_link; discovery.py:enqueue'),
        ('실패 즉시 재시도','429는 즉시 재시도하지 않고 deadline/queue 보존','requests_control.py:admit,record; discovery.py:drain'),
        ('다른 모듈의 제한 공유','같은 서비스는 SQLite 상태와 프로세스 잠금을 공유','requests_control.py:service_for,service_serialized; semantic get_page admission'),
        ('모든 Notion PARTIAL','기존 일괄 정책. 추가로 DB 필터를 toggle로 오인하고 가로 스크롤 불변을 이동으로 판단한 실제 결함 확인','browser.py:_fetch; 수정 후 운영 DB 24→36 관찰 행, STABLE_SCROLL_BOUNDARY. 전체 DB 완전성은 미확인'),
        ('View/레코드 중복','고유 페이지 ID와 관찰 View 출처를 분리','recovery.py:recover_run; source_inventory discovery_observations/observed_view_ids'),
        ('Frontier 복원','기존 Run 재개·원본/실패 DOM 복구·Run 잠금 검증','collection_recovery_report.json; run.json; run_lock.py'),
        ('78회 비용','Embedding 59회가 주된 원인; 8필드 독립 호출이 아님','baseline_audit.json; performance_comparison.md'),
        ('SDK/앱 중복 retry','SDK max_retries=0. GET 계층만 제한된 재시도','providers.py:OpenAIProvider; security.py:SafeHTTP'),
        ('Structured 실패','실패 Usage와 예약을 구분하고 큰 입력은 작은 단위로 분리','providers.py:_parse_structured; analysis.py:analysis_chunks; structured_error events'),
        ('필드별 검증 호출','업무당 통합 Review. quote/schema/URL/관계는 결정론적 검사','analysis.py:validate_tasks,citation_excerpts; bounded TaskPatch'),
        ('Run 간 재사용','영속 model/prompt/schema/reasoning cache, immutable source snapshot의 잠금 병합','providers.py:_structured_key,embed; tools/extract_snapshot.py')]
    audit='\n\n## 개선 후 18개 항목 재검증\n\n생성 시각: '+now()+'\n\n| 번호 | 항목 | 확인 결과 | 근거 |\n|---:|---|---|---|\n'
    audit+='\n'.join(f'| {i} | {name} | {result} | {evidence} |' for i,(name,result,evidence) in enumerate(audit_rows,1))
    audit+='\n\n추가 확인: 문서 분석 보류 청크가 semantic_references 목적의 별도 호출로 다시 전송되는 경로를 실제 실행에서 찾아 중단·수정했습니다. 분석이 없는 청크는 semantic_deferred로 남깁니다. 11월 28일까지 사용자 승인으로 전체 Run 토큰 상한을 200만→400만→500만으로 변경하고 비용 상한 10달러·모델·추론 수준을 보존했습니다. 11월 29일에는 사용자 승인으로 비용 상한을 15달러로 올리고 Root 하위 3단계 및 부서별 업무 재정의를 우선하도록 변경했습니다. 이후 별도 승인으로 토큰 상한만 600만으로 늘렸고 비용 상한 15달러를 유지했습니다. 중단한 유료 요청의 미확인 예약을 환급하거나 성공으로 꾸미지 않았습니다.\n'
    path=out/'implementation_audit.md';initial=path.read_text(encoding='utf-8').split('\n\n## 개선 후 18개 항목 재검증')[0]
    path.write_text(initial+audit,encoding='utf-8')
    atomic_json(out/'api_usage_report.json',comparisons)
    comparison='# 실제 성능 비교\n\n'+now()+'\n\n'
    comparison+='## 동일 입력 오프라인 재생\n\n동일 공개 교육 문서, 1,200자 청크, 기존 실제 질의 54개와 저장된 실제 벡터를 사용했습니다. 네트워크 요청과 유료 호출은 모두 0회입니다. 생성한 임의 벡터를 사용하지 않았습니다. 초기화·인덱싱·검색 시간을 포함합니다.\n\n'
    comparison+='| 방식 | Embedding 함수 호출 | 결과가 있는 질의 | 재생 초 |\n|---|---:|---:|---:|\n'
    for label in ('baseline','improved'):
        p=replay[label];comparison+=f"| {label} | {p['embedding_method_invocations']} | {p['queries_with_matches']}/{p['query_count']} | {p['replay_seconds']:.6f} |\n"
    comparison+='\n함수 호출 수는 실제 청구 요청 수가 아닙니다. 결과 존재만 확인했으며 의미적 정확도의 동등성을 증명하지 않습니다. 원본: [retrieval_replay.json](retrieval_replay.json).\n\n## 실제 API 실행\n\n'
    comparison+='| 실행 | 유료 시도 | Usage 응답 | 구조화 오류 | 업무 | 실제 Usage 기반 추정 USD | 보수적 예약 포함 USD |\n|---|---:|---:|---:|---:|---:|---:|\n'
    for label,p in comparisons.items():
        u=p['summary'];comparison+=f"| {label} | {u.get('calls',0)} | {p['response_usage_events']} | {p['structured_errors']} | {p['tasks']} | {u.get('estimated_actual_cost_usd',u.get('estimated_cost_usd',0)):.6f} | {u.get('estimated_cost_usd',0):.6f} |\n"
    comparison+='\n기존 표본과 개선 표본은 같은 원문을 쓰지만 프롬프트·그룹화·출력 업무 수·수동 재검토 횟수가 달라 엄격한 A/B 실험이 아닙니다. 78→12를 동일 품질의 확정 감소율로 보고하지 않습니다. 전체 회사 Run은 자료 범위가 달라 표본과 직접 비교하지 않습니다. 실제 청구액은 제공자의 청구서를 확인해야 합니다.\n\n'
    comparison+='8항목 구조/원문 인용 품질 비교(의미적 동등성의 증명은 아님):\n\n'
    comparison+='| 표본 | 8항목 업무 | 인용 오류 | 메타데이터 오류 | 독립 검토 |\n|---|---:|---:|---:|---|\n'
    for label in ('legacy_one_source','improved_one_source'):
        p=comparisons[label];comparison+=f"| {label} | {p['eight_field_tasks']}/{p['tasks']} | {p['quote_issues']} | {p['metadata_issues']} | {json.dumps(p['reviews'],ensure_ascii=False)} |\n"
    comparison+='\n원문 해시·모델·목적별 호출/토큰·요청 소요시간 합계는 api_usage_report.json에 저장했습니다. 병렬 호출 시간의 합계는 전체 실행 벽시계 시간이 아닙니다. 수동 중단을 포함한 회사 Run의 벽시계 시간은 표본 성능과 직접 비교하지 않습니다.\n'
    comparison+='## 브라우저 요청\n\n기존 실행은 페이지 시도만 기록하여 실제 asset HTTP 총횟수를 복원할 수 없습니다. 따라서 개선 전후 네트워크 절감률은 미측정입니다. 개선 후 페이지 방문·외부 요청·애플리케이션 자산 캐시 hit는 [request_diagnostics.json](request_diagnostics.json)에 각각 기록했습니다. 전역 누적값과 실행별 browser_metrics를 구분합니다.\n'
    (out/'performance_comparison.md').write_text(comparison,encoding='utf-8')
    report=f'''# 기존 MVP 개선 및 실제 실행 검증

기준 시각: {summary['generated_at']}. Run: `{RUN}`. 상태: **{state['status']}** / {state['phase']}. 현재 승인 기준 예산 차단 활성 여부: `{budget_active}`. 기존 budget_block과 제한 목록에는 이전 상한에서 멈춘 이력이 남아 있습니다.

기존 자료를 이어서 실행했습니다. 현재 확인한 범위의 결과이며 전체 회사의 숨은 자료·전체 DB 레코드 수집 완료를 뜻하지 않습니다.

현재 MVP는 **부서별 업무 정의·통합·수정·재정의**를 우선합니다. Notion 분석 범위는 Root(0단계)에서 실제 관찰 링크를 최대 3번 따라간 페이지입니다. 범위 밖 원본은 보존하고 분석·검색·근거에서 제외합니다. 외부 자료는 허용된 페이지에서 연결된 자료를 사용합니다. 아래 전체 수집 수치는 과거 저장 자료까지 포함하며, 이번 분석 범위와 구분합니다.

현재 범위: `{state.get('analysis_scope')}`.

업무 통합: `{state.get('task_focus_scope')}`. 기존 정의와 검토는 이력에 보존합니다. 현재 기본 UI에는 데이터 수집과 정의된 업무 보기 두 버튼만 있습니다. 시스템이 활동 단위로 업무를 분리·통합·재결합하고 변경된 업무만 재정의·독립 검토합니다. 사용자는 업무명을 클릭하여 14항목의 표준 업무 정의서만 열람합니다. 원문 링크와 인용·진단 정보는 기본 화면에 표시하지 않습니다. 기존 8항목 정의와 근거 검증은 내부에 보존합니다.

현재 생성 업무 {len(state['tasks'])}개와 독립 검토 결과 `{summary['review_verdicts']}`를 저장했습니다. 원문 인용 오류 {quote_issues}건, 메타데이터 오류 {meta_issues}건입니다. PARTIAL은 수행 주체·목적·절차·실적 등의 미확인 정보가 남았다는 뜻이며 검증 완료로 바꾸지 않았습니다. 실제 재정의 이력 {len(state.get('task_revisions',[]))}회는 원본 정의와 검토를 함께 보존합니다. 상세 측정: [업무 중심 실행 결과](outputs/task_focus_result.json).


## 1. 기존 문제의 원인

- urllib 403/Cloudflare 1010은 클라이언트별 거부였고, requests 200은 HTML shell이었습니다. 실제 Edge DOM 접근 성공을 보존했습니다.
- 과거 429는 HTML·필수 JavaScript에서 실제 관찰됐습니다. 서버 내부 원인이나 정확한 허용 속도는 확인할 수 없습니다. 기존 코드에는 Retry-After 30초 절단, 전체 큐 중단, 공유하지 않는 재시도 상태가 있었습니다.
- 기존 Browser/Context는 매 문서 생성이 아니라 새 Notion host 발견 때 재시작했습니다. 한 페이지를 순차 사용했습니다. route 보안 검사를 유지하면서 공개 정적 자산의 영속 캐시를 추가했습니다.
- 과거 모든 Notion PARTIAL은 일괄적인 상태 정책이었습니다. 현재는 안정된 스크롤 경계·로딩·미해결 블록·관찰 View 범위와 전체성 미확인을 나눕니다.
- 과거 78회는 Embedding 59회, 문서/조직/그룹화 각 1회, 업무 정의 성공 5회, 검토 10회와 실패 1회였습니다. SDK 자동 재시도는 원래 0이었으며 필드별 8회 호출이 아니었습니다.

[초기 코드·산출물 진단](outputs/implementation_audit.md), [API·검색 비교](outputs/performance_comparison.md).

## 2. 수정한 기능과 보존

`requests_control.py`, `security.py`, `browser.py`, `connectors.py`, `mcp_connector.py`, `discovery.py`, `semantic_tools.py`, `analysis.py`, `schemas.py`, `storage.py`, `retrieval.py`, `graph.py`, `sheet_stats.py`, `calendar_data.py`, `recovery.py`, `export.py`, `connector_status.py`, `service.py`, `main.py`, `config.py`, 설정·테스트·기존 Streamlit 화면을 개선했습니다.

공유 플랫폼 제어와 Retry-After/circuit, Edge/Context 재사용, 자산·원본 캐시, 누적 DOM/레코드 ID, 안전한 체크포인트와 Run 잠금, 원본 버전 보존, 읽기 전용 공식 API/MCP, 문서 분석 캐시와 3개 병렬 호출, 계층적 업무 그룹화, 통합 8항목 정의, 필드 수정·근거 재검토를 연결했습니다. 모델명과 추론 수준은 바꾸지 않았습니다.

기존 원본 보존 **{preserved}/{original}**, 기존 테스트 원문 보존 `{all(original_tests.values())}`, API 3개 설정 보존 `{all(credentials.values())}`. SQLite-consistent 백업: `data/backups/20261127T030459Z` 및 `data/backups/paused_20261127T040619Z`. 최신 코드·DB 체크포인트는 [백업 기록](outputs/latest_checkpoint_backup.json)에 저장합니다. 원본 미디어 파일은 기존 경로에 보존합니다.

## 3. 실제 자료 수집 결과

알려진 고유 리소스 **{len(known)}**, 본문 수집 **{len(fetched)}**, 큐 **{len(state['queue'])}**. 본문 수집과 완전 수집은 다릅니다. 실패 재시도와 대기 자료가 겹치므로 단순 합산하지 않습니다.

```json
{json.dumps({'platforms':summary['fetched_platforms'],'content':summary['content_statuses']},ensure_ascii=False,indent=2)}
```

관찰 DB {len(databases)}개, 고유 관찰 레코드 {len(records)}개, 그중 본문 확보 {record_bodies}개. 전체 레코드 수·숨은 View·전체 Relation은 미검증입니다. DB 제목/행 메타데이터와 개별 본문은 구분했습니다.

기존 Sheets 2개·7개 탭은 원본 XLSX와 수식/계산값을 보존하고 Python으로 집계했습니다. 기존 233/74행에는 헤더가 포함됩니다. 추가 발견한 채용 Sheets는 다른 URL에서 동일한 원본 JSON 내용이 확인되어 원본 둘 다 보존하고 중복 분석에서 제외했습니다. 공개 Calendar는 자료에서 유도한 기간의 67개 이벤트를 실제 수집했습니다. Google Docs HTML과 텍스트는 내용이 일치했고 표·이미지·링크는 0개였습니다. 기존 프로필 이미지 4개는 로컬 확인 후 업무 분석에서 제외했습니다.

[전체 인벤토리](outputs/{RUN}/source_inventory.json), [수집 범위](outputs/{RUN}/coverage_report.json), [공개 문서 검증](outputs/docs_export_validation.json).

## 4. 실제 AI 분석 결과

현재 유효 청크 **{summary['analyzed_current_chunks']}/{len(chunks)}**, 업무 **{len(state['tasks'])}**. 필수 8항목 구조 존재: `{summary['eight_fields_present']}`. 항목이 존재하는 것과 근거가 충분한 것은 다릅니다. 인용 문제 {quote_issues}, 메타데이터 문제 {meta_issues}건을 별도 표시합니다.

성공한 업무 분류 {summary['recovered_clustering_batches']}개 배치를 API 재호출 없이 복구했습니다. 정확한 본문 복사본의 분석 재사용은 원문 인용을 새 블록 위치에 대응시킨 결정론적 처리이며 새 모델 호출이나 독립 검토가 아닙니다. 검증 실패 인용과 변경된 문서는 재사용하지 않습니다. 키워드·그래프 검색에 근거가 없거나 AI가 임베딩 도구를 명시적으로 선택할 때 임베딩을 구축합니다. 추가 자료는 기존 조직 요약과 업무 그룹에 증분 통합합니다.

```json
{json.dumps({'documents':summary['analysis_statuses'],'departments':summary['tasks_by_department'],'types':summary['task_types'],'reviews':summary['review_verdicts'],'references':summary['references'],'actual_tool_events':summary['semantic_tool_events']},ensure_ascii=False,indent=2)}
```

교육 예시·실습 참가자 행동과 회사 업무를 구분하며 제외 신호와 미분류 신호도 보존합니다. 참조를 못 찾았을 때 해결 완료로 집계하지 않습니다. 의미 탐색은 문서별 최대 10개 도구, Run별 최대 20회 모델 도구 호출로 제한하여 동일 검색의 반복과 전체 예산 소진을 방지합니다. 미해결 참조는 그대로 남깁니다.

[조직 분석](outputs/{RUN}/organization_profile.md), [부서별 업무](outputs/{RUN}/department_task_inventory.md), [8항목 정의](outputs/{RUN}/task_definitions.md), [필드별 근거·독립 검토](outputs/{RUN}/validation_report.md), [실제 도구 실행](outputs/{RUN}/semantic_discovery_log.jsonl).

후보 판정: `{summary['task_candidate_decisions']}`. 아직 유료 통합 정의를 작성하지 못한 후보 {summary['unverified_zero_call_drafts']}개는 [기존 근거 기반 초안](outputs/{RUN}/task_drafts.md)으로 보존합니다. 새 API 호출 없이 이미 추출한 활동·요건·자료·절차·산출물을 정리했으며, 목적·범위·담당 부서 등 확인되지 않은 정보는 UNKNOWN으로 남겼습니다. 이 초안은 독립 의미 검토가 끝난 업무 정의로 집계하지 않습니다.

## 5. 성능과 비용

사용자 승인 상한은 합산 600만 토큰·추정 15달러입니다. 캐시 우선 재개는 저장된 후보를 현재 허용된 원문과 대조하고 새 문서 추출을 생략합니다. 변경된 범위에 맞춰 기존 사실로 조직과 후보를 한 번 정리하고, 같은 범위 재개에서는 통합 결과를 재사용합니다. 새 자료는 미분석으로 남깁니다. 11월 28일의 [캐시 재개 측정](outputs/cached_synthesis_result.json)과 11월 29일의 [업무 중심 재개 측정](outputs/task_focus_result.json)을 구분합니다. 모델·추론 수준은 유지했습니다.

[비교 보고서](outputs/performance_comparison.md)를 확인하세요. 실패·중단 요청의 예약량과 실제 Usage를 분리합니다. 현재 보수적 추정 비용은 **${state.get('usage',{}).get('estimated_cost_usd',0):.6f}**이며 청구액이 아닙니다. 비공개 사내 자료는 외부 AI에 보내지 않았으며 채용 개별 행은 로컬에 두고 집계만 사용했습니다. 기본 30분 캐시 쓰기 단가를 반영하도록 비용 계산을 바로잡았습니다. 과거 쓰기 세부 수치가 없는 Usage는 입력 전체에 쓰기 단가를 적용한 상한이며, 원래 이벤트는 보존했습니다. [재계산 증거](outputs/cache_write_pricing_reconciliation.json), [OpenAI 공식 캐시 가격](https://developers.openai.com/api/docs/guides/prompt-caching).

## 6. API 및 인증

기존 OpenAI API와 3개 환경변수를 그대로 사용합니다. 추가 인증 없이 확인된 공개 자료를 수집했습니다.

- Notion API: 승인된 Integration 또는 PAT를 로컬 `NOTION_API_TOKEN`에 설정하고 대상 자료 접근 권한을 부여해야 합니다. 공개 사이트라는 사실만으로 다른 workspace 권한이 생기지 않습니다. [공식 시작 안내](https://developers.notion.com/guides/notion-api/quick-start).
- Notion MCP: `main.py mcp-auth`를 실행해 정상 OAuth 동의 절차를 완료합니다. 토큰은 Windows DPAPI로 저장하고 읽기 도구만 허용합니다. 실제 비인증 initialize는 401이었고, 인증된 회사 자료 연결은 미검증입니다. [공식 클라이언트 안내](https://developers.notion.com/guides/mcp/build-mcp-client).
- 별도로 Codex에 연결된 Notion 도구에서는 공개 Root 본문과 교육 DB의 schema/View 메타데이터 조회에 성공했습니다. 운영 DB와 data-source 직접 fetch는 NOT_FOUND, 저장 View 행 조회는 INVALID_ARGUMENT로 실패했습니다. 이 결과는 별도 MVP의 OAuth 인증 성공이나 DB 전수 조회 성공이 아닙니다. [Root 검증](outputs/mcp_codex_validation.json), [DB 검증](outputs/mcp_codex_database_validation.json).
- GitHub: 반복적인 비인증 한도를 줄이려면 GitHub Settings → Developer settings → Personal access tokens → Fine-grained tokens에서 최소 권한·유효기간으로 생성해 로컬 `GITHUB_TOKEN`에 입력합니다. 공개 저장소에는 기본 읽기 범위가 있으며 비공개 저장소는 승인된 대상과 Contents read 권한이 필요합니다. 조직 정책을 따릅니다. [공식 토큰 안내](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/managing-your-personal-access-tokens).
- 현재 공개 Calendar/iCal·Sheets/Docs에는 추가 인증이 필요하지 않았습니다. 비공개 Google 자료는 별도 승인된 읽기 OAuth/서비스 계정이 필요합니다. 토큰을 채팅으로 보내지 마세요.
- 추가 Drive 폴더는 익명 GET에서 실제 accounts.google.com/ServiceLogin으로 302 리다이렉트됐습니다. 읽기 전용 Drive API 폴더 목록·페이지네이션 어댑터는 구현했지만 인증된 실자료 호출은 미검증입니다. `GOOGLE_API_KEY`로 허용된 공개 범위 또는 승인된 `GOOGLE_OAUTH_TOKEN_FILE`/`GOOGLE_APPLICATION_CREDENTIALS`가 필요합니다. [실제 리다이렉트](outputs/drive_folder_validation.json), [공식 폴더 검색 안내](https://developers.google.com/workspace/drive/api/guides/search-files).

## 7. 검증 결과

자동 테스트 **{tests['tests']}개**, 실패 {tests['failures']}, 오류 {tests['errors']}. 기존 22개를 유지했습니다. 단일 MVP 화면의 두 버튼·표준 업무 표·수집 예약 경로 검사에서 예외 **{summary['ui_exceptions']}개**. 수집 버튼 검사는 mock 예약이며 새 회사 자료 다운로드를 실행한 검증은 아닙니다. `pip check`도 통과했습니다. Mock·오프라인 Edge fixture와 실제 회사 네트워크 실행은 구분했습니다.

[JUnit](outputs/test_results_improved.xml), [UI 결과](outputs/ui_validation_improved.json). 실제 회사 자료 검증 근거는 수집 인벤토리·원본·브라우저 snapshots·execution log입니다.

## 8. 재현 명령

```powershell
.\\.venv\\Scripts\\python.exe main.py doctor
.\\.venv\\Scripts\\python.exe main.py resume --run-id {RUN} --headed
.\\.venv\\Scripts\\python.exe main.py analyze --run-id {RUN} --synthesis-only
.\\.venv\\Scripts\\python.exe -m pytest -q
.\\.venv\\Scripts\\python.exe -m streamlit run frontend/app.py
```

요청 제한 상태와 next_request_at 이전에는 원격 재개하지 않습니다. 중앙 제어가 차단하며 다른 플랫폼과 로컬 작업은 계속할 수 있습니다. 예산 차단 시 자동으로 한도를 늘리지 않습니다.

## 9. 남은 범위

전체 DB의 숨은 View/Relation/권한 밖 레코드와 별도 MVP의 인증된 Notion API/MCP는 미검증입니다. 공개 DOM의 안정된 스크롤 끝은 전체 회사 자료의 끝을 증명하지 않습니다. Drive 폴더의 실자료 전체 조회, GitHub Issues/PR 심층 수집, PDF/Vision의 실제 회사 자료 분석, secondary LLM은 미구현 또는 실자료 미검증입니다. 알려진 다른 View의 출처를 보존하지만 브라우저의 모든 View selector를 자동 전환하는 기능은 검증되지 않았습니다.

보존된 제한 이력과 미완료 상태입니다. 과거 오류를 포함하며, 현재 플랫폼 접근 상태는 `connector_status.json`으로 구분합니다. 현재 분석 단계와 예산 차단 사유는 위 실행 상태와 budget_block을 기준으로 확인합니다. 토큰·추정 비용·호출 수 중 어느 상한이든 다음 요청을 예약할 수 없으면 유료 요청을 중단합니다.

```json
{json.dumps(state['limitations'],ensure_ascii=False,indent=2)}
```

상세 수치 원본: [improvement_summary.json](outputs/improvement_summary.json). 구현 완료와 전체 회사 자료·업무 분석 완료를 구분합니다.
'''
    (ROOT/'IMPROVEMENT_VALIDATION.md').write_text(report,encoding='utf-8')
    print(json.dumps({k:summary[k] for k in ('status','phase','known_resources','fetched','queue','tasks','tests','credentials_unchanged','original_raw_preserved')},ensure_ascii=True))

if __name__=='__main__':main()
