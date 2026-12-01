# 기존 MVP 개선 및 실제 실행 검증

기준 시각: 2026-11-29T08:27:02.949916+00:00. Run: `20261127T023017_c616a71e`. 상태: **PARTIAL** / EXPORTING. 현재 승인 기준 예산 차단 활성 여부: `False`. 기존 budget_block과 제한 목록에는 이전 상한에서 멈춘 이력이 남아 있습니다.

기존 자료를 이어서 실행했습니다. 현재 확인한 범위의 결과이며 전체 회사의 숨은 자료·전체 DB 레코드 수집 완료를 뜻하지 않습니다.

현재 MVP는 **부서별 업무 정의·통합·수정·재정의**를 우선합니다. Notion 분석 범위는 Root(0단계)에서 실제 관찰 링크를 최대 3번 따라간 페이지입니다. 범위 밖 원본은 보존하고 분석·검색·근거에서 제외합니다. 외부 자료는 허용된 페이지에서 연결된 자료를 사용합니다. 아래 전체 수집 수치는 과거 저장 자료까지 포함하며, 이번 분석 범위와 구분합니다.

현재 범위: `{'at': '2026-11-29T08:26:23.938073+00:00', 'root_depth': 0, 'max_notion_depth': 3, 'notion_included': 161, 'included_stored_sources': 212, 'excluded_stored_sources': 103, 'notion_depth_counts': {'3': 113, '4': 103, '2': 45, '0': 1, '1': 2}, 'queue_excluded': 0, 'policy': 'Shortest observed hyperlink route from Root; levels 0,1,2,3 included. Raw documents and historical results preserved. External evidence only from included source paths.'}`.

업무 통합: `{'at': '2026-11-29T08:25:29.135906+00:00', 'source_count_with_cached_analysis': 179, 'input_candidates': 39, 'refined_task_groups': 23, 'document_reextraction': False, 'policy': 'Department work definitions, merging and redefinition prioritized; source data remains preserved'}`. 기존 정의와 검토는 이력에 보존합니다. 현재 기본 UI에는 데이터 수집과 정의된 업무 보기 두 버튼만 있습니다. 시스템이 활동 단위로 업무를 분리·통합·재결합하고 변경된 업무만 재정의·독립 검토합니다. 사용자는 업무명을 클릭하여 14항목의 표준 업무 정의서만 열람합니다. 원문 링크와 인용·진단 정보는 기본 화면에 표시하지 않습니다. 기존 8항목 정의와 근거 검증은 내부에 보존합니다.

현재 생성 업무 23개와 독립 검토 결과 `{'PARTIAL': 23}`를 저장했습니다. 원문 인용 오류 0건, 메타데이터 오류 0건입니다. PARTIAL은 수행 주체·목적·절차·실적 등의 미확인 정보가 남았다는 뜻이며 검증 완료로 바꾸지 않았습니다. 실제 재정의 이력 3회는 원본 정의와 검토를 함께 보존합니다. 상세 측정: [업무 중심 실행 결과](outputs/task_focus_result.json).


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

기존 원본 보존 **27/27**, 기존 테스트 원문 보존 `True`, API 3개 설정 보존 `True`. SQLite-consistent 백업: `data/backups/20261127T030459Z` 및 `data/backups/paused_20261127T040619Z`. 최신 코드·DB 체크포인트는 [백업 기록](outputs/latest_checkpoint_backup.json)에 저장합니다. 원본 미디어 파일은 기존 경로에 보존합니다.

## 3. 실제 자료 수집 결과

알려진 고유 리소스 **317**, 본문 수집 **306**, 큐 **9**. 본문 수집과 완전 수집은 다릅니다. 실패 재시도와 대기 자료가 겹치므로 단순 합산하지 않습니다.

```json
{
  "platforms": {
    "github": 33,
    "image": 4,
    "google_calendar": 1,
    "google_docs": 1,
    "google_sheets": 3,
    "notion": 264
  },
  "content": {
    "BODY_NOT_COLLECTED": 11,
    "COMPLETE_VERIFIED": 22,
    "PARTIAL": 6,
    "COMPLETENESS_UNKNOWN": 23,
    "VISIBLE_CONTENT_COMPLETE": 255
  }
}
```

관찰 DB 6개, 고유 관찰 레코드 251개, 그중 본문 확보 251개. 전체 레코드 수·숨은 View·전체 Relation은 미검증입니다. DB 제목/행 메타데이터와 개별 본문은 구분했습니다.

기존 Sheets 2개·7개 탭은 원본 XLSX와 수식/계산값을 보존하고 Python으로 집계했습니다. 기존 233/74행에는 헤더가 포함됩니다. 추가 발견한 채용 Sheets는 다른 URL에서 동일한 원본 JSON 내용이 확인되어 원본 둘 다 보존하고 중복 분석에서 제외했습니다. 공개 Calendar는 자료에서 유도한 기간의 67개 이벤트를 실제 수집했습니다. Google Docs HTML과 텍스트는 내용이 일치했고 표·이미지·링크는 0개였습니다. 기존 프로필 이미지 4개는 로컬 확인 후 업무 분석에서 제외했습니다.

[전체 인벤토리](outputs/20261127T023017_c616a71e/source_inventory.json), [수집 범위](outputs/20261127T023017_c616a71e/coverage_report.json), [공개 문서 검증](outputs/docs_export_validation.json).

## 4. 실제 AI 분석 결과

현재 유효 청크 **198/226**, 업무 **23**. 필수 8항목 구조 존재: `True`. 항목이 존재하는 것과 근거가 충분한 것은 다릅니다. 인용 문제 0, 메타데이터 문제 0건을 별도 표시합니다.

성공한 업무 분류 13개 배치를 API 재호출 없이 복구했습니다. 정확한 본문 복사본의 분석 재사용은 원문 인용을 새 블록 위치에 대응시킨 결정론적 처리이며 새 모델 호출이나 독립 검토가 아닙니다. 검증 실패 인용과 변경된 문서는 재사용하지 않습니다. 키워드·그래프 검색에 근거가 없거나 AI가 임베딩 도구를 명시적으로 선택할 때 임베딩을 구축합니다. 추가 자료는 기존 조직 요약과 업무 그룹에 증분 통합합니다.

```json
{
  "documents": {
    "NOT_TESTED": 9,
    "PENDING_REVIEW": 14,
    "EXCLUDED_EXTERNAL_REFERENCE": 11,
    "EXCLUDED_IRRELEVANT": 4,
    "ANALYZED": 173,
    "EXCLUDED_DUPLICATE": 1,
    "EXCLUDED_DEPTH": 103
  },
  "departments": {
    "교육·지식관리부": 8,
    "운영·기획부": 9,
    "재무·회계부": 2,
    "미분류": 4
  },
  "types": {
    "OBSERVED": 7,
    "REVIEW": 4,
    "REQUIRED": 9,
    "PLANNED": 3
  },
  "reviews": {
    "PARTIAL": 23
  },
  "references": {
    "NOT_FOUND": 566,
    "AMBIGUOUS": 183,
    "RESOLVED": 179
  },
  "actual_tool_events": 20
}
```

교육 예시·실습 참가자 행동과 회사 업무를 구분하며 제외 신호와 미분류 신호도 보존합니다. 참조를 못 찾았을 때 해결 완료로 집계하지 않습니다. 의미 탐색은 문서별 최대 10개 도구, Run별 최대 20회 모델 도구 호출로 제한하여 동일 검색의 반복과 전체 예산 소진을 방지합니다. 미해결 참조는 그대로 남깁니다.

[조직 분석](outputs/20261127T023017_c616a71e/organization_profile.md), [부서별 업무](outputs/20261127T023017_c616a71e/department_task_inventory.md), [8항목 정의](outputs/20261127T023017_c616a71e/task_definitions.md), [필드별 근거·독립 검토](outputs/20261127T023017_c616a71e/validation_report.md), [실제 도구 실행](outputs/20261127T023017_c616a71e/semantic_discovery_log.jsonl).

후보 판정: `{'NEEDS_EVIDENCE': 13, 'DEFINE': 40, 'EXCLUDE': 1}`. 아직 유료 통합 정의를 작성하지 못한 후보 0개는 [기존 근거 기반 초안](outputs/20261127T023017_c616a71e/task_drafts.md)으로 보존합니다. 새 API 호출 없이 이미 추출한 활동·요건·자료·절차·산출물을 정리했으며, 목적·범위·담당 부서 등 확인되지 않은 정보는 UNKNOWN으로 남겼습니다. 이 초안은 독립 의미 검토가 끝난 업무 정의로 집계하지 않습니다.

## 5. 성능과 비용

사용자 승인 상한은 합산 600만 토큰·추정 15달러입니다. 캐시 우선 재개는 저장된 후보를 현재 허용된 원문과 대조하고 새 문서 추출을 생략합니다. 변경된 범위에 맞춰 기존 사실로 조직과 후보를 한 번 정리하고, 같은 범위 재개에서는 통합 결과를 재사용합니다. 새 자료는 미분석으로 남깁니다. 11월 28일의 [캐시 재개 측정](outputs/cached_synthesis_result.json)과 11월 29일의 [업무 중심 재개 측정](outputs/task_focus_result.json)을 구분합니다. 모델·추론 수준은 유지했습니다.

[비교 보고서](outputs/performance_comparison.md)를 확인하세요. 실패·중단 요청의 예약량과 실제 Usage를 분리합니다. 현재 보수적 추정 비용은 **$12.328791**이며 청구액이 아닙니다. 비공개 사내 자료는 외부 AI에 보내지 않았으며 채용 개별 행은 로컬에 두고 집계만 사용했습니다. 기본 30분 캐시 쓰기 단가를 반영하도록 비용 계산을 바로잡았습니다. 과거 쓰기 세부 수치가 없는 Usage는 입력 전체에 쓰기 단가를 적용한 상한이며, 원래 이벤트는 보존했습니다. [재계산 증거](outputs/cache_write_pricing_reconciliation.json), [OpenAI 공식 캐시 가격](https://developers.openai.com/api/docs/guides/prompt-caching).

## 6. API 및 인증

기존 OpenAI API와 3개 환경변수를 그대로 사용합니다. 추가 인증 없이 확인된 공개 자료를 수집했습니다.

- Notion API: 승인된 Integration 또는 PAT를 로컬 `NOTION_API_TOKEN`에 설정하고 대상 자료 접근 권한을 부여해야 합니다. 공개 사이트라는 사실만으로 다른 workspace 권한이 생기지 않습니다. [공식 시작 안내](https://developers.notion.com/guides/notion-api/quick-start).
- Notion MCP: `main.py mcp-auth`를 실행해 정상 OAuth 동의 절차를 완료합니다. 토큰은 Windows DPAPI로 저장하고 읽기 도구만 허용합니다. 실제 비인증 initialize는 401이었고, 인증된 회사 자료 연결은 미검증입니다. [공식 클라이언트 안내](https://developers.notion.com/guides/mcp/build-mcp-client).
- 별도로 Codex에 연결된 Notion 도구에서는 공개 Root 본문과 교육 DB의 schema/View 메타데이터 조회에 성공했습니다. 운영 DB와 data-source 직접 fetch는 NOT_FOUND, 저장 View 행 조회는 INVALID_ARGUMENT로 실패했습니다. 이 결과는 별도 MVP의 OAuth 인증 성공이나 DB 전수 조회 성공이 아닙니다. [Root 검증](outputs/mcp_codex_validation.json), [DB 검증](outputs/mcp_codex_database_validation.json).
- GitHub: 반복적인 비인증 한도를 줄이려면 GitHub Settings → Developer settings → Personal access tokens → Fine-grained tokens에서 최소 권한·유효기간으로 생성해 로컬 `GITHUB_TOKEN`에 입력합니다. 공개 저장소에는 기본 읽기 범위가 있으며 비공개 저장소는 승인된 대상과 Contents read 권한이 필요합니다. 조직 정책을 따릅니다. [공식 토큰 안내](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/managing-your-personal-access-tokens).
- 현재 공개 Calendar/iCal·Sheets/Docs에는 추가 인증이 필요하지 않았습니다. 비공개 Google 자료는 별도 승인된 읽기 OAuth/서비스 계정이 필요합니다. 토큰을 채팅으로 보내지 마세요.
- 추가 Drive 폴더는 익명 GET에서 실제 accounts.google.com/ServiceLogin으로 302 리다이렉트됐습니다. 읽기 전용 Drive API 폴더 목록·페이지네이션 어댑터는 구현했지만 인증된 실자료 호출은 미검증입니다. `GOOGLE_API_KEY`로 허용된 공개 범위 또는 승인된 `GOOGLE_OAUTH_TOKEN_FILE`/`GOOGLE_APPLICATION_CREDENTIALS`가 필요합니다. [실제 리다이렉트](outputs/drive_folder_validation.json), [공식 폴더 검색 안내](https://developers.google.com/workspace/drive/api/guides/search-files).

## 7. 검증 결과

자동 테스트 **113개**, 실패 0, 오류 0. 기존 22개를 유지했습니다. 단일 MVP 화면의 두 버튼·표준 업무 표·수집 예약 경로 검사에서 예외 **0개**. 수집 버튼 검사는 mock 예약이며 새 회사 자료 다운로드를 실행한 검증은 아닙니다. `pip check`도 통과했습니다. Mock·오프라인 Edge fixture와 실제 회사 네트워크 실행은 구분했습니다.

[JUnit](outputs/test_results_improved.xml), [UI 결과](outputs/ui_validation_improved.json). 실제 회사 자료 검증 근거는 수집 인벤토리·원본·브라우저 snapshots·execution log입니다.

## 8. 재현 명령

```powershell
.\.venv\Scripts\python.exe main.py doctor
.\.venv\Scripts\python.exe main.py resume --run-id 20261127T023017_c616a71e --headed
.\.venv\Scripts\python.exe main.py analyze --run-id 20261127T023017_c616a71e --synthesis-only
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m streamlit run frontend/app.py
```

요청 제한 상태와 next_request_at 이전에는 원격 재개하지 않습니다. 중앙 제어가 차단하며 다른 플랫폼과 로컬 작업은 계속할 수 있습니다. 예산 차단 시 자동으로 한도를 늘리지 않습니다.

## 9. 남은 범위

전체 DB의 숨은 View/Relation/권한 밖 레코드와 별도 MVP의 인증된 Notion API/MCP는 미검증입니다. 공개 DOM의 안정된 스크롤 끝은 전체 회사 자료의 끝을 증명하지 않습니다. Drive 폴더의 실자료 전체 조회, GitHub Issues/PR 심층 수집, PDF/Vision의 실제 회사 자료 분석, secondary LLM은 미구현 또는 실자료 미검증입니다. 알려진 다른 View의 출처를 보존하지만 브라우저의 모든 View selector를 자동 전환하는 기능은 검증되지 않았습니다.

보존된 제한 이력과 미완료 상태입니다. 과거 오류를 포함하며, 현재 플랫폼 접근 상태는 `connector_status.json`으로 구분합니다. 현재 분석 단계와 예산 차단 사유는 위 실행 상태와 budget_block을 기준으로 확인합니다. 토큰·추정 비용·호출 수 중 어느 상한이든 다음 요청을 예약할 수 없으면 유료 요청을 중단합니다.

```json
[
  "OSError: [Errno 22] Invalid argument",
  "Notion HTTP 429 on documents and essential JavaScript; collection stopped without challenge bypass. Resume queue preserved.",
  "Unauthenticated GitHub rate limit reached; provide GITHUB_TOKEN for remaining repositories.",
  "Public DOM cannot establish hidden-view or full relation completeness.",
  "Rate limited; frontier preserved. Retry after server cooldown: https://royal-voice-d1c.notion.site/b5975c7c556282a09ac88193cd8f98d2",
  "Request deferred; frontier preserved: github / RATE_LIMITED",
  "Company analysis is limited to saved source snapshot extract_20261127T082450; additional collected sources may remain unanalyzed",
  "Token limit reached",
  "Saved budget checkpoint: the pending paid request cannot fit the approved allowance; use collection or zero-call reuse until the budget is explicitly changed",
  "Estimated cost limit reached"
]
```

상세 수치 원본: [improvement_summary.json](outputs/improvement_summary.json). 구현 완료와 전체 회사 자료·업무 분석 완료를 구분합니다.
