# 실제 접근·수집 검증 보고서

검증일: 2026-11-27 (Asia/Seoul). 실제 Windows 컴퓨터의 Python 3.14.6 및 설치된 Microsoft Edge에서 실행했습니다.

## 결론

Root는 공개 접근 가능했습니다. Python 기본 urllib는 403/Cloudflare 1010, requests는 HTML 200, 화면을 띄운 Edge는 실제 Notion DOM을 반환했습니다. Root의 오류·비공개 상태로 단정한 접근을 수정했습니다. 이후 하위 페이지·데이터베이스·외부 자료 수집에 성공했으나 추가 요청에서 429가 발생해 전체 수집은 PARTIAL입니다.

## HTTP 및 브라우저 비교

| 방식 | 실제 결과 | 판정 |
|---|---|---|
| Python 기본 urllib | 403, Server=cloudflare, 본문 `error code: 1010`, Root 최종 URL 동일 | HTTP 클라이언트에 따른 거부 |
| requests 기본/직접 연결/일반 브라우저 헤더 | Root 200, 리다이렉트 없음, 초기 HTML shell | 원문 수집 성공으로 보지 않음 |
| Playwright 설치된 Edge, channel=msedge, headless=False | Root 200, 실제 제목·본문·블록·링크 | 공개 DOM 접근 확인 |
| 추가 하위 자료 | 일부 HTML/필수 JS에 429 | RATE_LIMITED, 큐 보존 |

`.env`의 키·모델명·추론 수준을 보존했습니다. 사용자 동의 후 공개 자료 외부 처리 허용만 true로 반영했습니다. 환경 프록시 변수 없음, WinHTTP Direct를 확인했습니다. 현재 실행은 같은 로컬 Windows의 네이티브 PowerShell/Python이었으며, 별도로 사용자가 실행한 터미널의 네트워크 상태는 직접 관찰하지 않았습니다. 따라서 Codex와 사용자 터미널 사이의 네트워크 차이는 입증되지 않았습니다.

403 원본 증거: [urllib headers/URL](outputs/access_diagnostics/urllib_baseline.json), [body](outputs/access_diagnostics/urllib_baseline.html). Root DOM 증거: [정규화·원본 스냅샷](outputs/access_diagnostics/root_collected.json), [최종 DOM](data/browser/20261127T023017_c616a71e/notion_42375c7c556281e5bed0e853c0abf636/final_dom.html). DB 브라우저 진단: [보고서](outputs/access_diagnostics/notion_40e75c7c556282c195b9016a14acd2af/report.json).

## 실제 수집 범위

Run: `20261127T023017_c616a71e`. 식별된 고유 리소스 187개, 수집 성공 27개, frontier 대기 147개. 대기 큐에는 실패 재시도가 일부 포함되므로 총 개수는 단순 합산하지 않았습니다.

| 플랫폼 | 수집 성공 |
|---|---|
| github | 4 |
| google_docs | 1 |
| google_sheets | 2 |
| image | 4 |
| notion | 16 |

### 실제 Notion 본문

이 URL들은 원문 링크·DB DOM에서 발견했습니다. 탐색 코드에 하위 URL이나 부서·업무 목록을 하드코딩하지 않았습니다.
- [2025 하반기 개발환경 사전 준비](https://royal-voice-d1c.notion.site/2025-12475c7c556283f7a54001cd9d950734): 16개 누적 블록. PARTIAL.
- [OpenAI 모델 선택 가이드](https://royal-voice-d1c.notion.site/OpenAI-22f75c7c55628239805d81068313e5ea): 7개 누적 블록. PARTIAL.
- [회의록 2025-08-18 사내 AI 정기 교육 기획](https://royal-voice-d1c.notion.site/2025-08-18-AI-33e75c7c556282b39bd6012343ceff21): 16개 누적 블록. PARTIAL.
- [Git 관련 자료 및 부록](https://royal-voice-d1c.notion.site/Git-37c75c7c55628231a49201649de2dfb7): 9개 누적 블록. PARTIAL.
- [정기 교육 세션](https://royal-voice-d1c.notion.site/40e75c7c556282c195b9016a14acd2af?v=c6375c7c556282cc92c008052e41ed18): 50개 누적 블록. PARTIAL.
- [제1회 홍철톤 ⎯ 엔지니어 미니 해커톤](https://royal-voice-d1c.notion.site/1-42375c7c556281e5bed0e853c0abf636): 73개 누적 블록. PARTIAL.
- [교육·지식관리부](https://royal-voice-d1c.notion.site/84d75c7c556282498ed30197762ede99): 18개 누적 블록. PARTIAL.
- [하반기 교육 회고와 다음 커리큘럼 개선](https://royal-voice-d1c.notion.site/8a175c7c556282c89efd0199afe1907c): 16개 누적 블록. PARTIAL.
- [개발환경 세팅 가이드](https://royal-voice-d1c.notion.site/8f475c7c5562834a98aa01d5e11bafb2): 8개 누적 블록. PARTIAL.
- [교육·지식 문서](https://royal-voice-d1c.notion.site/97775c7c55628370a5d101a867072369?v=9e975c7c55628257a92d8895d0380da5): 55개 누적 블록. PARTIAL.
- [API CALL (복사본)](https://royal-voice-d1c.notion.site/API-CALL-9b575c7c556282b3ad2601cf80635a5b): 5개 누적 블록. PARTIAL.
- [운영·기획부](https://familiar-candle-806.notion.site/p/bf7e2be5abd18381afcf8125f0ab5547): 67개 누적 블록. PARTIAL.
- [2025 하반기 사내 AI 정기 교육 커리큘럼](https://royal-voice-d1c.notion.site/2025-AI-d0975c7c556282bd85aa8199c2eb5fc9): 20개 누적 블록. PARTIAL.
- [[과제] 1회차 사내 공지 3줄 요약기](https://royal-voice-d1c.notion.site/1-3-dc275c7c556283c1af5301eadeee4874): 11개 누적 블록. PARTIAL.
- [개발환경 세팅과 API 호출 (개정판)](https://royal-voice-d1c.notion.site/API-dd175c7c55628220ac8281afe5ad4988): 58개 누적 블록. PARTIAL.
- [Model Serving과 Adapter 배포](https://royal-voice-d1c.notion.site/f3775c7c5562835ba3a00166c9a73077): 33개 누적 블록. PARTIAL.

### Google 자료
- [https://docs.google.com/spreadsheets/d/1Adfyu2guK1JCacHwyz3zZoWtpF5fx_lFcVGc3zjfkOw/edit](https://docs.google.com/spreadsheets/d/1Adfyu2guK1JCacHwyz3zZoWtpF5fx_lFcVGc3zjfkOw/edit): 5개 탭 (예산, 거래내역, 정산요청, 지급예정, 권한기준), 비어 있지 않은 행 233개. XLSX의 수식과 계산값을 분리 저장했습니다. 헤더 행도 행 수에 포함됩니다.
- [https://docs.google.com/spreadsheets/d/1SvY1T8lI2o0y9kKcX9pIl3CHLfHVvpg9/edit](https://docs.google.com/spreadsheets/d/1SvY1T8lI2o0y9kKcX9pIl3CHLfHVvpg9/edit): 2개 탭 (채용 현황, 지원자 기록), 비어 있지 않은 행 74개. XLSX의 수식과 계산값을 분리 저장했습니다. 헤더 행도 행 수에 포함됩니다.
- Google Docs 공개 텍스트 export 1개, 공개 Drive 이미지 4개를 실제 내려받았습니다. 이미지 의미 분석은 수행하지 않았습니다.

### 데이터베이스 레코드 범위

최종 저장 DOM에서 실제 `.notion-collection-item[data-block-id]` 82개를 오프라인 재색인했습니다. 이는 서로 다른 관찰 행 ID의 합계이며 전체 DB 레코드 수의 증명이 아닙니다. 당시 최종 화면은 가상화로 일부 행이 사라져 있어 완전한 수집이라고 보고하지 않습니다. 수정된 커넥터는 각 스크롤 시점의 record ID를 누적합니다. 새로 큐에 등록한 레코드의 추가 개별 조회는 JavaScript 429로 완료하지 못했습니다. 교육 자료 등 실제 하위 페이지 본문도 별도로 수집했습니다.

[전체 인벤토리](outputs/20261127T023017_c616a71e/source_inventory.json), [수집 보고서](outputs/20261127T023017_c616a71e/discovery_report.md), [재개 큐·상태](outputs/20261127T023017_c616a71e/run.json).

## 실제 AI 실행

기존 OpenAI 설정으로 모델 인증, Structured Outputs, Function Calling, Embedding의 합성 입력 호출을 성공했습니다. [진단 원본](outputs/doctor.json). Vision 호출은 실행하지 않았습니다.

공개 교육부 문서의 의미 탐색 표본: Run `20261127T023644_a57e5f75`, 모델 호출 5회, 자연어 참조 5개. 모델이 선택한 그래프·본문·검색 도구를 실제 실행했습니다. 자료함·실습 저장소·Calendar·이전 버전 참조를 추출했으며 해결되지 않은 참조를 완료로 집계하지 않았습니다. [실제 도구 로그](outputs/20261127T023644_a57e5f75/semantic_discovery_log.jsonl).

8개 필드 정의·검토 표본: Run `20261127T024548_b4584ffa`, 공개 교육부 문서 1개만 사용했습니다. 상태 `PARTIAL`. 전체 회사 조직·부서별 업무의 최종 분석 결과가 아닙니다.
- 사내 AI 정기 교육 운영: 교육·지식관리부, OBSERVED, 검토 PARTIAL.
- 교육 자료와 실습 저장소 제작·개정: 교육·지식관리부, REQUIRED, 검토 PARTIAL.
- 교육·지식 자료 관리: 교육·지식관리부, OBSERVED, 검토 PARTIAL.
- 반기별 커리큘럼 기획과 회고: 교육·지식관리부, INFERRED, 검토 PARTIAL.
- 상·하반기 프로젝트 발표회 운영 지원: 교육·지식관리부, OBSERVED, 검토 PARTIAL.

[8개 필드 업무 정의서](outputs/20261127T024548_b4584ffa/task_definitions.md), [필드별 원문 인용·검토](outputs/20261127T024548_b4584ffa/validation_report.md). 원문 인용 존재 검사는 의미적 검증과 구분합니다.

### API 사용량

실패 요청은 보수적 예약량을 유지합니다. 아래 비용은 실제 청구액이 아닙니다. 사용 중인 모델의 공식 short-context Standard 가격을 설정했고, cached input은 더 높은 일반 input 단가로 보수적으로 계산했습니다.

| 실행 | 유료 시도 | 입력/출력 토큰 또는 예약량 | 추정 USD |
|---|---:|---:|---:|
| doctor_2026-11-27T023105.530582+0000 | 3 | 158 / 26 | 0.000284 |
| 20261127T023644_a57e5f75 | 5 | 17456 / 1104 | 0.022976 |
| 20261127T024440_c93e022e | 1 | 13084 / 4000 | 0.033084 |
| 20261127T024548_b4584ffa | 78 | 78940 / 32620 | 0.239324 |

## 검증과 제약

자동 테스트 22개 통과. [JUnit 결과](outputs/test_results.xml). 실제 Edge의 오프라인 DOM fixture와 HTTP/도구 mock 테스트를 포함하며, 이를 실제 회사 자료 검증으로 계산하지 않았습니다. 실제 회사 자료 결과는 위 수집 인벤토리와 브라우저 스냅샷을 근거로 합니다. Streamlit AppTest의 9개 화면 모두 예외 0개였고, 실제 Streamlit 서버 health는 HTTP 200이었습니다. pip check도 통과했습니다.

- 추가 Notion 조회는 429 때문에 중단했습니다. challenge 우회나 인증 세션 재사용은 하지 않았습니다. 공개 DOM의 숨은 View·전체 Relation 완전성은 미확인입니다.
- 공개 GitHub 조직과 일부 저장소를 읽었으나 비인증 API 한도로 나머지 요청이 거부되었습니다. 기존 일반 오류는 ACCESS_DENIED로 기록되어 있으며 실제 원인은 rate-limit 응답입니다.
- Calendar는 조회 기간과 Google API 인증이 없어 미수집입니다. Google의 비공개 자료는 권한을 설정해야 접근할 수 있습니다.
- 공식 Notion API 어댑터는 구현했으나 NOTION_API_TOKEN이 없어 회사 자료 통합 호출은 미검증입니다. 공개 페이지라고 토큰 접근이 자동으로 허용되지는 않습니다.
- Notion MCP는 공식 문서를 검토했지만 transport/OAuth 연결을 구현하지 않았습니다. 연결 성공 또는 지원 완료로 보고하지 않습니다. [공식 MCP 안내](https://developers.notion.com/guides/mcp/overview).
- 전체 회사의 최종 조직도·부서별 업무 목록·완전한 8항목 정의·커버리지 검증은 완료하지 못했습니다. 단일 공개 문서 표본과 구분해야 합니다.

## 재현 명령

```powershell
.\.venv\Scripts\python.exe tools/diagnose_access.py
.\.venv\Scripts\python.exe main.py doctor --live
.\.venv\Scripts\python.exe main.py discover --run-id 20261127T023017_c616a71e --headed
.\.venv\Scripts\python.exe main.py resume --run-id 20261127T023017_c616a71e --headed
.\.venv\Scripts\python.exe -m pytest -q
```

서버의 제한이 유지되는 동안 반복 실행하지 마세요. 공식 API로 전환하려면 로컬 `.env`의 NOTION_API_TOKEN과 대상 페이지 접근 권한을 설정하세요. 토큰 값은 채팅으로 보낼 필요가 없습니다.


## 후속 비용 계산 정정 (2026-11-28)

위 API 비용은 당시 계산식의 역사적 수치입니다. 이후 기본 프롬프트 캐시 쓰기 단가가 누락된 것을 확인해 과거 Usage를 보수적으로 재계산했습니다. 과거 원본 이벤트는 보존했으며, 최신 합산 비용과 계산 근거는 [개선 검증 보고서](IMPROVEMENT_VALIDATION.md) 및 [재계산 기록](outputs/cache_write_pricing_reconciliation.json)을 기준으로 확인하세요. 실제 청구액으로 확정한 수치는 아닙니다.
