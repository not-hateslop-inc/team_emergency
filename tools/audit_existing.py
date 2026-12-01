"""Offline baseline audit and SQLite-consistent backup. Never prints credentials."""
import ast
from collections import Counter, defaultdict
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil
import sqlite3
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from config import ROOT, Settings
from knowledge_engine.storage import atomic_json

RUNS=['20261127T023017_c616a71e','20261127T023644_a57e5f75','20261127T024548_b4584ffa']

def main():
    s=Settings();out=s.path('OUTPUT_DIR','./outputs');out.mkdir(exist_ok=True)
    stamp=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    backup=s.path('DATA_DIR','./data')/'backups'/stamp;backup.mkdir(parents=True)
    db=sqlite3.connect(s.path('SQLITE_PATH','./data/knowledge.db'))
    target=sqlite3.connect(backup/'knowledge.db');db.backup(target);target.close()
    for path in [ROOT/'.env',ROOT/'.env.example',ROOT/'config.py',ROOT/'knowledge_engine',ROOT/'frontend',ROOT/'tests']:
        if path.is_dir():shutil.copytree(path,backup/path.name)
        elif path.exists():shutil.copy2(path,backup/path.name)
    evidence={};profiles={}
    for rid in RUNS:
        state=json.loads(db.execute('SELECT value FROM runs WHERE id=?',(rid,)).fetchone()[0])
        docs=[json.loads(r[0]) for r in db.execute('SELECT value FROM sources WHERE run=?',(rid,))]
        events=[{'at':a,'kind':k,'value':json.loads(v)} for a,k,v in db.execute('SELECT at,kind,value FROM events WHERE run=? ORDER BY rowid',(rid,))]
        if (out/rid).exists():shutil.copytree(out/rid,backup/'outputs'/rid)
        successes=[e for e in events if e['kind']=='api_usage']
        purposes=Counter(e['value'].get('purpose') for e in successes)
        by_purpose={p:{'successes':sum(e['value'].get('purpose')==p for e in successes),
                       'input_tokens':sum(e['value'].get('input_tokens',0) for e in successes if e['value'].get('purpose')==p),
                       'output_tokens':sum(e['value'].get('output_tokens',0) for e in successes if e['value'].get('purpose')==p),
                       'seconds':sum(e['value'].get('seconds',0) for e in successes if e['value'].get('purpose')==p)} for p in purposes}
        profiles[rid]={'sources':len(docs),'queue':len(state.get('queue',[])),
            'unique_resources':len({d['source_id'] for d in docs}|{__import__('knowledge_engine.security',fromlist=['source_key']).source_key(x['url']) for x in state.get('queue',[])}),
            'source_statuses':dict(Counter(d['access_status'] for d in docs)),
            'event_kinds':dict(Counter(e['kind'] for e in events)), 'usage':state.get('usage',{}),'api_by_purpose':by_purpose,
            'errors':[e for e in events if e['kind']=='api_error'],'analyses':len(state.get('analyses',{})),
            'tasks':len(state.get('tasks',[])),'reviews':len(state.get('reviews',{})),
            'elapsed_wall_seconds':(datetime.fromisoformat(state['updated_at'])-datetime.fromisoformat(state['created_at'])).total_seconds()}
        for name in ('source_inventory.json','discovery_report.md','run.json','semantic_discovery_log.jsonl',
                     'task_definitions.md','validation_report.md','execution_log.jsonl','api_usage_report.json'):
            path=out/rid/name
            evidence[str(path.relative_to(ROOT))]={'exists':path.exists()}
            if path.exists():
                data=path.read_bytes();evidence[str(path.relative_to(ROOT))].update(bytes=len(data),sha256=hashlib.sha256(data).hexdigest())
    for path in [out/'doctor.json',out/'test_results.xml',ROOT/'README.md',ROOT/'ACCESS_VALIDATION.md']:
        if path.exists():evidence[str(path.relative_to(ROOT))]={'bytes':len(path.read_bytes()),'sha256':hashlib.sha256(path.read_bytes()).hexdigest()}
    diagnostics=[]
    for path in list((out/'access_diagnostics').rglob('*.json'))+list((s.path('DATA_DIR','./data')/'browser').rglob('failure.json')):
        try:
            value=json.loads(path.read_text(encoding='utf-8'))
            diagnostics.append({'file':str(path.relative_to(ROOT)),'status':value.get('status'),
                'http_modes':[{k:x.get(k) for k in ('mode','status','body_bytes')} for x in value.get('http',[])],
                'browser_status':value.get('browser',{}).get('status'),
                'essential_failures':dict(Counter(x.get('status') for x in value.get('response_failures',[])))})
        except (ValueError,UnicodeError):pass
    snapshots=[]
    for path in (s.path('DATA_DIR','./data')/'browser'/RUNS[0]).glob('*/snapshots.json'):
        shots=json.loads(path.read_text(encoding='utf-8'));ids={b['id'] for shot in shots for b in shot.get('blocks',[])}
        snapshots.append({'source_id':path.parent.name,'snapshots':len(shots),'unique_blocks':len(ids),'path':str(path.relative_to(ROOT))})
    lines={}
    for path in [ROOT/'knowledge_engine'/x for x in ['browser.py','security.py','discovery.py','providers.py','analysis.py','retrieval.py','service.py','storage.py','connectors.py']]:
        code=path.read_text(encoding='utf-8');tree=ast.parse(code)
        lines[path.name]={n.name:n.lineno for n in ast.walk(tree) if isinstance(n,(ast.ClassDef,ast.FunctionDef))}
    baseline={'created_at':stamp,'backup':str(backup.relative_to(ROOT)),'runs':profiles,'evidence_files':evidence,
        'diagnostics':diagnostics,'snapshots':snapshots,'code_symbols':lines,
        'credential_fingerprints':{k:hashlib.sha256(s.get(k).encode()).hexdigest() for k in ('OPENAI_API_KEY','OPENAI_MODEL','OPENAI_REASONING_EFFORT')},
        'env_names':[line.split('=',1)[0] for line in (ROOT/'.env').read_text(encoding='utf-8-sig').splitlines() if '=' in line and not line.startswith('#')]}
    atomic_json(out/'baseline_audit.json',baseline)
    sample=profiles[RUNS[2]]
    notes=[
        ('Browser/Context 재생성','확인','browser.py:_start는 page가 있으면 재사용. 새 Notion host 발견 시 fetch가 close 후 재시작함. 매 문서 재생성은 아님.','허용 host를 사전 수집하고 실행 내 생성·재사용 횟수를 계측한다.'),
        ('동시 페이지','확인','browser.py는 context.new_page() 한 개. 크롤러도 순차 실행.','플랫폼 동시 실행 수 1을 중앙 제어한다.'),
        ('실제 요청 수','미측정','fetch_start는 페이지 시도만 기록. 과거 asset별 HTTP 총 횟수는 기록하지 않아 복원 불가.','실제 request/response와 캐시 hit를 분리 계측한다.'),
        ('HTTP 캐시','확인','context.route 사용. 자체 _assets 캐시는 실행 중 메모리에서만 유지하고 브라우저 재시작 후 사라짐.','공개 cacheable 정적 자산의 만료·hit·miss를 기록하고 재사용한다.'),
        ('429 전파','결함 확인','discovery.drain은 전역 cooldown으로 전체 큐를 정지. SafeHTTP는 별도 최대 4회 시도하며 Retry-After를 30초로 잘라 대기. 도구·SDK와 공유 상태 없음.','영속 플랫폼별 circuit breaker와 중앙 retry 정책으로 통합한다.'),
        ('GitHub 403','결함 확인','security.py는 모든 403을 ACCESS_DENIED로 분류.','rate-limit 헤더·본문·reset을 보고 RATE_LIMITED와 권한 거부를 구분한다.'),
        ('Notion PARTIAL','상태 정책 확인','browser.py는 성공한 모든 공개 DOM에 processing_status=PARTIAL을 고정한다. 개별 누락 증명이 아니라 공개 DOM의 전체성 미입증 정책.','가시 범위 완전성과 전체 DB 완전성을 구분하고 이유를 개별 기록한다.'),
        ('View/Frontier','결함 확인','source_key는 페이지 ID로 중복 제거하나 ScopePolicy.grant_link setdefault와 enqueue 조기 return이 다른 View·부모 경로를 버릴 수 있음.','리소스 ID는 통합하고 모든 원본 View·발견 경로를 보존한다.'),
        ('원본 XLSX','결함 확인','GoogleConnector.sheets는 XLSX bytes를 메모리에서 읽고 JSON으로 변환하지만 다운로드된 XLSX 파일 자체를 보존하지 않음. 기존 바이너리는 현재 저장 구조에 없음.','기존 JSON은 보존. 재요청 없이 원본 XLSX가 존재한다고 보고하지 않고 다음 허용된 다운로드부터 저장한다.'),
        ('78회 원인','로그 확인',json.dumps(sample['api_by_purpose'],ensure_ascii=False),'Embedding 질의 다수가 차지. 모든 시도를 추론 호출로 해석하지 않는다.'),
        ('LLM 재시도/검토','확인','OpenAI SDK max_retries=0. 필드별 8회 호출이 아니라 업무당 TaskDefinition 한 번, Review 한 번. 실행자가 리뷰를 비우고 재실행한 기록 및 구조화 출력 실패 1회가 있음.','reasoning/prompt/context 포함 캐시 키, 검토 fingerprint와 신규 근거 없는 종료를 적용한다.'),
        ('분석 캐시','부분 지원','SQLite cache는 Run 공통. 그러나 key에 reasoning effort/명시적 목적 버전이 없고 state analyses는 chunk_id만 검사.','정확한 캐시 버전과 source content hash를 사용해 잘못된 재사용을 막는다.'),
        ('추가 탐색','미완성 확인','리뷰 missing_queries마다 search.search가 query embedding API를 호출하고 결과만 event에 기록. 정의 수정·재검증 연결이 없음.','로컬 검색 우선, fingerprint/변경 감지 후 제한된 수정·재검증 루프로 연결한다.'),
        ('복원 가능성','확인',f'기존 source {profiles[RUNS[0]]["sources"]}, queue {profiles[RUNS[0]]["queue"]}. SQLite-consistent backup 작성: {backup.relative_to(ROOT)}.','기존 Run ID와 원본 보존하며 복원한다.')]
    report='# 기존 구현 정밀 진단\n\n네트워크 및 유료 API 호출 없이 원본 코드·SQLite·기존 출력·진단 JSON·누적 DOM을 읽었습니다.\n\n'
    report+='| 조사 항목 | 확인 여부 | 근거와 영향 | 개선 |\n|---|---|---|---|\n'
    report+='\n'.join('| '+' | '.join(str(x).replace('|','/').replace('\n',' ') for x in row)+' |' for row in notes)
    report+='\n\n## 기존 API 성공 이벤트 집계\n\n```json\n'+json.dumps(sample,ensure_ascii=False,indent=2)+'\n```\n'
    report+='\n실패 요청의 예약량은 실제 usage와 구분해야 합니다. 과거 HTTP 총 요청 수·retry 헤더가 저장되지 않은 부분은 추정으로 채우지 않았습니다. 증거별 해시·DOM 수치·정확한 코드 행은 baseline_audit.json에 있습니다.\n'
    (out/'implementation_audit.md').write_text(s.redact(report),encoding='utf-8')
    print(json.dumps({'backup':str(backup.relative_to(ROOT)),'sample_api_by_purpose':sample['api_by_purpose'],
                      'sample_errors':len(sample['errors']),'snapshot_sources':len(snapshots)},ensure_ascii=True))

if __name__=='__main__':main()
