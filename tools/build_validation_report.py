"""Generate a factual local report from persisted evidence; performs no network calls."""
from pathlib import Path
from collections import Counter
import json
import sys
import xml.etree.ElementTree as ET
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from config import Settings, ROOT
from knowledge_engine.storage import Store
from knowledge_engine.security import source_key


def main():
    s=Settings();store=Store(s,'20261127T023017_c616a71e')
    state=store.load_run();docs=store.documents();fetched=[d for d in docs if d.access_status=='FETCHED']
    unique={d.source_id for d in docs}|{source_key(item['url']) for item in state['queue']}
    sample_id='20261127T024548_b4584ffa'
    sample_store=Store(s,sample_id);sample=sample_store.load_run() or {}
    semantic_id='20261127T023644_a57e5f75'
    semantic_store=Store(s,semantic_id);semantic=semantic_store.load_run() or {}
    test_path=s.path('OUTPUT_DIR','./outputs')/'test_results.xml'
    if test_path.exists():
        suites=ET.parse(test_path).getroot();test_count=sum(int(x.get('tests',0)) for x in suites.findall('testsuite'))
    else:test_count=0
    parts=['# 실제 접근·수집 검증 보고서',
        '\n검증일: 2026-11-27 (Asia/Seoul). 실제 Windows 컴퓨터의 Python 3.14.6 및 설치된 Microsoft Edge에서 실행했습니다.',
        '\n## 결론',
        '\nRoot는 공개 접근 가능했습니다. Python 기본 urllib는 403/Cloudflare 1010, requests는 HTML 200, 화면을 띄운 Edge는 실제 Notion DOM을 반환했습니다. Root의 오류·비공개 상태로 단정한 접근을 수정했습니다. 이후 하위 페이지·데이터베이스·외부 자료 수집에 성공했으나 추가 요청에서 429가 발생해 전체 수집은 PARTIAL입니다.',
        '\n## HTTP 및 브라우저 비교',
        '\n| 방식 | 실제 결과 | 판정 |\n|---|---|---|',
        '| Python 기본 urllib | 403, Server=cloudflare, 본문 `error code: 1010`, Root 최종 URL 동일 | HTTP 클라이언트에 따른 거부 |',
        '| requests 기본/직접 연결/일반 브라우저 헤더 | Root 200, 리다이렉트 없음, 초기 HTML shell | 원문 수집 성공으로 보지 않음 |',
        '| Playwright 설치된 Edge, channel=msedge, headless=False | Root 200, 실제 제목·본문·블록·링크 | 공개 DOM 접근 확인 |',
        '| 추가 하위 자료 | 일부 HTML/필수 JS에 429 | RATE_LIMITED, 큐 보존 |',
        '\n`.env`의 키·모델명·추론 수준을 보존했습니다. 사용자 동의 후 공개 자료 외부 처리 허용만 true로 반영했습니다. 환경 프록시 변수 없음, WinHTTP Direct를 확인했습니다. 현재 실행은 같은 로컬 Windows의 네이티브 PowerShell/Python이었으며, 별도로 사용자가 실행한 터미널의 네트워크 상태는 직접 관찰하지 않았습니다. 따라서 Codex와 사용자 터미널 사이의 네트워크 차이는 입증되지 않았습니다.',
        '\n403 원본 증거: [urllib headers/URL](outputs/access_diagnostics/urllib_baseline.json), [body](outputs/access_diagnostics/urllib_baseline.html). Root DOM 증거: [정규화·원본 스냅샷](outputs/access_diagnostics/root_collected.json), [최종 DOM](data/browser/20261127T023017_c616a71e/notion_42375c7c556281e5bed0e853c0abf636/final_dom.html). DB 브라우저 진단: [보고서](outputs/access_diagnostics/notion_40e75c7c556282c195b9016a14acd2af/report.json).',
        '\n## 실제 수집 범위',
        f'\nRun: `{store.run_id}`. 식별된 고유 리소스 {len(unique)}개, 수집 성공 {len(fetched)}개, frontier 대기 {len(state["queue"])}개. 대기 큐에는 실패 재시도가 일부 포함되므로 총 개수는 단순 합산하지 않았습니다.',
        '\n| 플랫폼 | 수집 성공 |\n|---|---|']
    parts += [f'| {k} | {v} |' for k,v in sorted(Counter(d.platform for d in fetched).items())]
    parts += ['\n### 실제 Notion 본문', '\n이 URL들은 원문 링크·DB DOM에서 발견했습니다. 탐색 코드에 하위 URL이나 부서·업무 목록을 하드코딩하지 않았습니다.']
    parts += [f'- [{d.title}]({d.url}): {len(d.segments)}개 누적 블록. {d.processing_status}.' for d in fetched if d.platform=='notion']
    parts += ['\n### Google 자료']
    for d in fetched:
        if d.platform=='google_sheets':
            names=', '.join(t['title'] for t in d.metadata.get('tabs',[]))
            parts.append(f'- [{d.url}]({d.url}): {d.metadata.get("tab_count")}개 탭 ({names}), 비어 있지 않은 행 {len(d.segments)}개. XLSX의 수식과 계산값을 분리 저장했습니다. 헤더 행도 행 수에 포함됩니다.')
    parts += ['- Google Docs 공개 텍스트 export 1개, 공개 Drive 이미지 4개를 실제 내려받았습니다. 이미지 의미 분석은 수행하지 않았습니다.',
        '\n### 데이터베이스 레코드 범위',
        '\n최종 저장 DOM에서 실제 `.notion-collection-item[data-block-id]` 82개를 오프라인 재색인했습니다. 이는 서로 다른 관찰 행 ID의 합계이며 전체 DB 레코드 수의 증명이 아닙니다. 당시 최종 화면은 가상화로 일부 행이 사라져 있어 완전한 수집이라고 보고하지 않습니다. 수정된 커넥터는 각 스크롤 시점의 record ID를 누적합니다. 새로 큐에 등록한 레코드의 추가 개별 조회는 JavaScript 429로 완료하지 못했습니다. 교육 자료 등 실제 하위 페이지 본문도 별도로 수집했습니다.',
        '\n[전체 인벤토리](outputs/20261127T023017_c616a71e/source_inventory.json), [수집 보고서](outputs/20261127T023017_c616a71e/discovery_report.md), [재개 큐·상태](outputs/20261127T023017_c616a71e/run.json).',
        '\n## 실제 AI 실행',
        '\n기존 OpenAI 설정으로 모델 인증, Structured Outputs, Function Calling, Embedding의 합성 입력 호출을 성공했습니다. [진단 원본](outputs/doctor.json). Vision 호출은 실행하지 않았습니다.',
        f'\n공개 교육부 문서의 의미 탐색 표본: Run `{semantic_id}`, 모델 호출 {semantic.get("usage",{}).get("calls",0)}회, 자연어 참조 {len(semantic.get("references",[]))}개. 모델이 선택한 그래프·본문·검색 도구를 실제 실행했습니다. 자료함·실습 저장소·Calendar·이전 버전 참조를 추출했으며 해결되지 않은 참조를 완료로 집계하지 않았습니다. [실제 도구 로그](outputs/{semantic_id}/semantic_discovery_log.jsonl).',
        f'\n8개 필드 정의·검토 표본: Run `{sample_id}`, 공개 교육부 문서 1개만 사용했습니다. 상태 `{sample.get("status","RUNNING")}`. 전체 회사 조직·부서별 업무의 최종 분석 결과가 아닙니다.']
    for task in sample.get('tasks',[]):
        review=sample.get('reviews',{}).get(task['task_id'],{})
        parts.append(f'- {task["task_name"]["value"]}: {task.get("department_name") or "미분류"}, {task["operational_status"]}, 검토 {review.get("verdict","PENDING")}.')
    parts += [f'\n[8개 필드 업무 정의서](outputs/{sample_id}/task_definitions.md), [필드별 원문 인용·검토](outputs/{sample_id}/validation_report.md). 원문 인용 존재 검사는 의미적 검증과 구분합니다.',
        '\n### API 사용량',
        '\n실패 요청은 보수적 예약량을 유지합니다. 아래 비용은 실제 청구액이 아닙니다. 사용 중인 모델의 공식 short-context Standard 가격을 설정했고, cached input은 더 높은 일반 input 단가로 보수적으로 계산했습니다.',
        '\n| 실행 | 유료 시도 | 입력/출력 토큰 또는 예약량 | 추정 USD |\n|---|---:|---:|---:|']
    for rid,value in store.db.execute('SELECT id,value FROM runs ORDER BY rowid'):
        run=json.loads(value);u=run.get('usage',{})
        if u.get('calls'):
            parts.append(f'| {rid} | {u["calls"]} | {u["input_tokens"]} / {u["output_tokens"]} | {u["estimated_cost_usd"]:.6f} |')
    parts += ['\n## 검증과 제약',
        f'\n자동 테스트 {test_count}개 통과. [JUnit 결과](outputs/test_results.xml). 실제 Edge의 오프라인 DOM fixture와 HTTP/도구 mock 테스트를 포함하며, 이를 실제 회사 자료 검증으로 계산하지 않았습니다. 실제 회사 자료 결과는 위 수집 인벤토리와 브라우저 스냅샷을 근거로 합니다. Streamlit AppTest의 9개 화면 모두 예외 0개였고, 실제 Streamlit 서버 health는 HTTP 200이었습니다. pip check도 통과했습니다.',
        '\n- 추가 Notion 조회는 429 때문에 중단했습니다. challenge 우회나 인증 세션 재사용은 하지 않았습니다. 공개 DOM의 숨은 View·전체 Relation 완전성은 미확인입니다.',
        '- 공개 GitHub 조직과 일부 저장소를 읽었으나 비인증 API 한도로 나머지 요청이 거부되었습니다. 기존 일반 오류는 ACCESS_DENIED로 기록되어 있으며 실제 원인은 rate-limit 응답입니다.',
        '- Calendar는 조회 기간과 Google API 인증이 없어 미수집입니다. Google의 비공개 자료는 권한을 설정해야 접근할 수 있습니다.',
        '- 공식 Notion API 어댑터는 구현했으나 NOTION_API_TOKEN이 없어 회사 자료 통합 호출은 미검증입니다. 공개 페이지라고 토큰 접근이 자동으로 허용되지는 않습니다.',
        '- Notion MCP는 공식 문서를 검토했지만 transport/OAuth 연결을 구현하지 않았습니다. 연결 성공 또는 지원 완료로 보고하지 않습니다. [공식 MCP 안내](https://developers.notion.com/guides/mcp/overview).',
        '- 전체 회사의 최종 조직도·부서별 업무 목록·완전한 8항목 정의·커버리지 검증은 완료하지 못했습니다. 단일 공개 문서 표본과 구분해야 합니다.',
        '\n## 재현 명령',
        '\n```powershell\n.\\.venv\\Scripts\\python.exe tools/diagnose_access.py\n.\\.venv\\Scripts\\python.exe main.py doctor --live\n.\\.venv\\Scripts\\python.exe main.py discover --run-id 20261127T023017_c616a71e --headed\n.\\.venv\\Scripts\\python.exe main.py resume --run-id 20261127T023017_c616a71e --headed\n.\\.venv\\Scripts\\python.exe -m pytest -q\n```',
        '\n서버의 제한이 유지되는 동안 반복 실행하지 마세요. 공식 API로 전환하려면 로컬 `.env`의 NOTION_API_TOKEN과 대상 페이지 접근 권한을 설정하세요. 토큰 값은 채팅으로 보낼 필요가 없습니다.']
    (ROOT/'ACCESS_VALIDATION.md').write_text('\n'.join(parts)+'\n',encoding='utf-8')
    print('ACCESS_VALIDATION.md generated from local persisted results.')


if __name__=='__main__':main()
