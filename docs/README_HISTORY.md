# 이전 README 기록

현재 사용법은 [루트 README](../README.md)를 기준으로 합니다. 아래는 이전 기능·검증·명령 기록이며 현재 화면 안내가 아닙니다.

# 업무 자동화 진단 및 실행 에이전트

현재 일반 화면은 **업무 핸드북 → 업무별 진행(사람 예시 선택·평가·시험·비교) → 기업 분석 보고서** 순서입니다. 화면을 여는 것만으로 자동화하지 않습니다. 세 예시를 누르면 준비·처리·검수·수정 시간, 시간당 인건비와 건당 API·운영비 설정을 바로 보여주고 시간·비용의 조건부 결론을 계산합니다. 세 예시는 실측과 분리합니다. 자료 수집은 사이드바 자료 관리에 있습니다. 월간 물량·도입비·유지비·검수 품질 가정을 바꿔 월간 효과·회수 시점과 최종 권고까지 비교할 수 있습니다. [시연 안내](../docs/DEMO_GUIDE.md)를 참고하세요. 최신 흐름과 검증은 [현재 화면 안내](../docs/guided_validation.md)를 확인하세요.

기업 업무 정의 → AI 대체 평가 → 교육 공지 자동화 → 사람·AI 수행 비교 → 조건부 시간·비용 효과 보고서를 연결한 Python·Streamlit MVP입니다. 현재 자동화 실행은 교육 실습 준비·공지 활동 한 건을 대상으로 합니다.

새로 내려받은 팀원은 **[GitHub 버전 설치·데이터 안내](../GITHUB_SETUP.md)**부터 확인하세요. 코드 저장소에는 실제 수집 자료·DB·실행 결과·비밀키를 포함하지 않습니다. 기능·검증 범위는 [교육 자동화 구현 안내](../EDUCATION_MVP.md)에 있습니다.

## 이전 사용자 화면 — 저장 자료 자동 분석 (이력)

아래는 이전 자동 실행 방식의 설명입니다. 현재 화면은 문서 첫 문단의 검토 후 선택 실행 흐름을 따릅니다.

이전 작업 공간은 **업무 핸드북 / 전환 현황 / 자동화 평가 / 업무 실행 / 업무 비교 / 기업 분석 보고서**입니다. 번호·개발용 데이터 입력·실행 명세 입력을 제거했습니다. 부서와 업무를 고르거나 **전체 분석 실행**을 누르면 기존 자료로 판정·실행·비교·최종 보고서가 연결됩니다. 입력할 코드는 없습니다.

```powershell
.\.venv\Scripts\python.exe tools/complete_company_results.py
.\.venv\Scripts\python.exe tools/validate_guided_mvp.py
.\.venv\Scripts\python.exe -m streamlit run frontend/app.py --server.address 127.0.0.1
```

모든 업무는 현재 기준 O/X와 최종 수행 방식을 가집니다. 업무 전체 판정과 일부 보조 활동 판정을 구분합니다. 시간·인건비를 발명하지 않으며, 기록된 작업량과 실제 도구 실행시간을 비교합니다. 외부 기업의 절감률을 현재 회사에 대입하지 않습니다. 자세한 평가 원칙은 [운영 판정과 조사 자료](../docs/research_and_operating_policy.md)를 확인하세요. 아래 확장 초기 설명은 개발 이력이며 현재 일반 사용자 화면에는 적용하지 않습니다.

현재 저장 자료 검증: 업무 22개·활동 433개 판정, 일부 활동 자동화 19개·사람 수행 유지 3개, 연결된 실행 80개 범위 검사 통과. 전체 테스트 163개와 실제 화면의 재무 업무 실행 버튼을 검증했습니다. [현재 화면과 결과 검증](../docs/guided_validation.md).

## STEP 04–07 초기 확장 이력 (2026-12-02)

기존 업무 핸드북과 STEP 01–03을 유지하고 사이드바에 **전환 현황 / 자동화 사전 평가 / 업무 도구 실행 / 측정과 비교 실험 / 조직 시나리오**를 추가했습니다. 화면 조회는 유료 AI를 호출하지 않습니다. 최신 업무 버전 연결은 기존 결과를 읽으며 재수집·재정의를 하지 않습니다.

```powershell
.\.venv\Scripts\python.exe tools/automation_mvp.py sync
.\.venv\Scripts\python.exe tools/automation_mvp.py demonstrate
.\.venv\Scripts\python.exe tools/automation_mvp.py status
.\.venv\Scripts\python.exe tools/automation_mvp.py export --format markdown
.\.venv\Scripts\python.exe -m streamlit run frontend/app.py --server.address 127.0.0.1
```

`demonstrate`는 저장된 자료로 교육 자료 점검·재무 열 합계/누락/중복 후보 검사·인수인계 체크리스트·일정 집계를 실행합니다. 원본을 변경하거나 외부 자료를 다시 수집하지 않습니다. 결정론적 보조 도구이며 업무 전체의 AI 대체 효과를 검증한 결과가 아닙니다. 실측 인간 기록·단가·운영비가 없어 실제 비교 절감률과 기업 전체 필요 인력은 미확인입니다. 원래 유료 Run의 `WAITING_FOR_BUDGET`은 그대로 유지합니다.

신규 DB는 기존 SQLite에 FK와 migration을 가진 extension records/links 및 21개 typed view로 추가합니다. 원본 backup은 `data/backups/step04_07/knowledge_before.sqlite`이며 원본·인증·출력 제외 정책은 유지됩니다. 예산 대기 중에도 로컬 개발·계산·테스트는 가능합니다.

상세: [구조](../docs/architecture.md), [측정 방법과 입력 형식](../docs/measurement_methodology.md), [구현 상태](../docs/implementation_status.md), [검증](../docs/validation_report.md), [리소스](../docs/resource_usage.md).

공개 Root Notion URL에서 자료를 모으고 부서별 업무를 자동 정의하는 Python MVP입니다. 현재 핵심은 업무의 자동 통합·분리·재결합과 결과 열람입니다. 전체 회사의 전수 수집·분석 완료를 주장하지 않습니다.

## 초기 업무 핸드북 화면 (이력)

업무 핸드북에는 **데이터 수집**과 **정의된 업무 보기** 두 버튼을 표시합니다. 수집 버튼은 기존 자료를 재사용하며 제한된 수집과 업무 정리를 백그라운드에서 수행합니다. 사용자가 업무를 골라 합치거나 나눌 필요가 없습니다. 시스템이 활동 단위로 업무를 나누고 다른 업무의 일부·전체와 다시 결합하며, 바뀐 업무만 재작성하고 독립 검토합니다. 교체안의 검토가 끝나기 전에는 기존 결과를 유지합니다.

부서별 업무명을 클릭하면 **정의 항목 / 업무 내용** 표가 열립니다. 업무 ID, 업무명, 업무 목적, 수행 주체, 발생 조건, 입력 데이터, 수행 과정, 판단 기준, 예외 상황, 결과물, 결과물 사용 주체, 업무 빈도, 소요 시간, 근거 자료명 등 14개 항목을 제공합니다. 원문에 없는 시간·빈도·판단 조건은 **확인 필요**로 남깁니다. 원문 인용과 링크는 내부에 보존하고 이 화면에서는 표시하지 않습니다. 결과를 보는 동작은 유료 API를 호출하지 않습니다.

수집 범위는 Notion Root 0단계부터 하위 3단계입니다. 한 번의 수집은 기본 8개 방문 시도로 제한하며 수집량·업무 자동 정리 한도는 `config/system.json`에서 관리합니다. 기존 600만 토큰·15달러 상한, 모델·추론 수준은 유지합니다. 이전 진단 화면은 `frontend/diagnostics.py`에 보존했으며 기본 앱에는 노출하지 않습니다.

2026-11-27~28 개선: 기존 Run·원본·DOM·분석 결과를 백업하고 플랫폼별 요청 제어, 영속 캐시, Frontier 복원, 공개 Calendar, 실제 MCP OAuth 클라이언트 및 제한된 필드 수정·재검토를 추가했습니다. 성공한 업무 분류 배치 재개, 동일 본문 분석의 인용 대응 재사용, 키워드 검색 후 필요한 경우에만 임베딩 호출도 지원합니다. 최신 수치와 차단 범위는 [개선 검증 보고서](../IMPROVEMENT_VALIDATION.md), 원인 진단은 [implementation_audit.md](../outputs/implementation_audit.md)를 확인하세요.

## 설치와 실행

Windows PowerShell, Python 3.14.6, 설치된 Microsoft Edge에서 검증했습니다.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.lock.txt
.\.venv\Scripts\python.exe main.py doctor
.\.venv\Scripts\python.exe main.py doctor --live
.\.venv\Scripts\python.exe main.py discover --headed
.\.venv\Scripts\python.exe main.py run --headed
.\.venv\Scripts\python.exe main.py resume --run-id <RUN_ID> --headed
.\.venv\Scripts\python.exe main.py analyze --run-id <RUN_ID>
.\.venv\Scripts\python.exe main.py validate --run-id <RUN_ID>
.\.venv\Scripts\python.exe main.py recover --run-id 20261127T023017_c616a71e
.\.venv\Scripts\python.exe main.py analyze --run-id 20261127T023017_c616a71e --local-only
.\.venv\Scripts\python.exe main.py discover --run-id 20261127T023017_c616a71e --platform github --max-pages 3
.\.venv\Scripts\python.exe main.py mcp-probe
.\.venv\Scripts\python.exe main.py mcp-auth
.\.venv\Scripts\python.exe -m streamlit run frontend/app.py
```

`doctor --live`는 인증과 합성 입력에 대한 실제 API 기능 검사를 수행하며 유료 호출이 발생할 수 있습니다. `discover`는 결정론적 수집만 실행하고, `run`/`resume`은 의미 탐색과 분석까지 진행합니다. 실행 ID를 생략하면 가장 최근 실행을 사용하므로, 수집 기록과 표본 분석 기록이 함께 있을 때는 `--run-id`를 지정하세요. `validate`는 저장된 업무의 원문 인용을 다시 검사합니다. 독립 AI 검토는 분석 파이프라인에 포함됩니다.

Edge는 `channel="msedge"`로 실행합니다. `--headed`는 실제 브라우저 창을 표시합니다. 일반 실행에서는 `BROWSER_HEADLESS` 설정을 따릅니다. 설치된 Edge가 필요하며, Playwright 전용 Chromium 다운로드는 필요하지 않습니다. Edge가 없는 환경은 현재 브라우저 어댑터를 변경해야 합니다.

## 인증과 외부 AI 처리

기존 `.env`의 `OPENAI_API_KEY`, `OPENAI_MODEL`, `OPENAI_REASONING_EFFORT`를 보존했습니다. 새 모델명이 비어 있으면 기존 `OPENAI_MODEL`을 사용하며 모델을 자동 교체하지 않습니다. 역할별 `LLM_DISCOVERY_MODEL`, `LLM_DOCUMENT_MODEL`, `LLM_ANALYSIS_MODEL`, `LLM_VALIDATION_MODEL`, `LLM_VISION_MODEL`은 선택 사항입니다.

`.env`는 위 세 필드로 단순화했습니다. 일반 동작·예산·동의·경로 설정은 `config/system.json`에 있습니다. 공식 API 등의 추가 인증은 사용할 때만 `.env`에 추가합니다. OpenAI 키로 Notion 권한이 부여되지는 않습니다. 같은 Run의 동시 실행은 OS 잠금으로 거부합니다. `--local-only`는 원격 자료 수집을 막으며 허용된 LLM·Embedding API는 사용합니다.

사용자가 이 대화에서 공개 회사 자료의 외부 분석을 허용하여 `ALLOW_EXTERNAL_LLM_PROCESSING=true`를 반영했습니다. 이 값을 false로 바꾸면 회사 원문의 외부 LLM·Embedding 전송을 차단합니다. 이번 허용은 공개 자료에 한정하며, 인증으로 읽은 비공개 자료는 로컬 수집 후 AI 분석 대상에서 제외합니다. `ALLOW_SENSITIVE_DATA_TO_LLM=false` 상태에서는 이메일·전화번호·주민등록번호 패턴과 설정된 인증 정보를 마스킹합니다. 모든 종류의 민감정보를 탐지하는 완전한 DLP는 아니므로 실제 개인정보가 있는 문서의 전송 허용은 신중하게 설정해야 합니다.

| 설정 | 용도·필수 여부 | 발급·권한 | 없을 때 |
|---|---|---|---|
| `OPENAI_API_KEY` 또는 `LLM_API_KEY` | AI 분석에 필수 | OpenAI API 프로젝트 키. Codex 구독과 별개 | 로컬 수집·저장·키워드/그래프 조회 가능 |
| `NOTION_API_TOKEN` | 공식 API 수집에 필요, 공개 DOM 수집에는 선택 | Notion Developer Portal에서 접근 권한을 가진 PAT 또는 connection token 발급. 대상 페이지·DB 접근 권한 필요 | 공개 Edge DOM 수집 |
| `NOTION_API_VERSION` | 공식 API 스키마 | 비어 있으면 확인한 `2026-03-11` 사용 | 브라우저 수집은 영향 없음 |
| `GOOGLE_API_KEY` | 공개 Sheets/Calendar API에 선택 | Google Cloud에서 해당 API 활성화·키 제한 | 공개 Sheets XLSX·Docs 텍스트 export 사용 |
| `GOOGLE_APPLICATION_CREDENTIALS` | 비공개 Google 자료에 선택 | 로컬 service-account JSON 경로. 해당 계정에 자료 공유 | 공개 자료만 접근 |
| `GOOGLE_OAUTH_TOKEN_FILE` | 사용자 승인 Google 읽기에 선택 | 읽기 전용 범위의 authorized-user token JSON 경로 | 공개 export만 사용 |
| `GITHUB_TOKEN` | 비공개 저장소·호출 한도 확대에 선택 | GitHub fine-grained token, 허용 저장소 읽기 권한 | 공개 REST API의 낮은 비인증 호출 한도 |
| `CALENDAR_TIME_MIN/MAX` | 기간을 직접 지정할 때 선택 | `config/system.json`의 RFC3339 시각 | 실제 관찰 문서의 날짜로 제한된 운영 기간을 추론; 근거가 없으면 대기 |
| `EMBEDDING_API_KEY` | 별도 임베딩 인증에 선택 | OpenAI 키 | 같은 OpenAI provider의 기존 키 재사용 |

실제 인증 값은 채팅·소스코드·UI에 넣지 말고 `.env` 또는 로컬 인증 파일에만 입력하세요. Google OAuth 발급 UI는 구현하지 않았습니다. `GOOGLE_OAUTH_CLIENT_SECRET_FILE` 항목만 채워서는 인증이 완료되지 않습니다. Notion MCP는 아래 `mcp-auth` 흐름을 제공합니다.

공식 Notion MCP transport/OAuth 어댑터를 구현했으며 비인증 endpoint 검사에서 실제 401을 확인했습니다. 인증된 연결 성공을 뜻하지 않습니다. 서버는 사용자 계정의 승인과 workspace 접근 권한이 필요합니다. 공식 안내: [Notion MCP](https://developers.notion.com/guides/mcp/overview), [API quickstart](https://developers.notion.com/guides/notion-api/quick-start), [API versioning](https://developers.notion.com/reference/versioning).

## 접근 문제 재현과 수정

```powershell
.\.venv\Scripts\python.exe tools/diagnose_access.py
.\.venv\Scripts\python.exe tools/diagnose_access.py --url '<발견된 실제 URL>'
```

진단기는 Windows의 기본 requests, 환경 프록시를 끈 requests, 일반 브라우저 헤더의 requests, 실제 표시되는 Edge를 비교합니다. 응답 헤더·본문·최종 URL·리다이렉트, Edge의 제목·본문·링크·스크린샷, 콘솔·페이지 오류·실패 응답을 `outputs/access_diagnostics/<SOURCE_ID>/`에 저장합니다. Windows 콘솔 인코딩은 UTF-8로 설정합니다.

2026-11-27에 같은 컴퓨터에서 Python 기본 urllib는 Cloudflare의 `403`, `error code: 1010`을 반환했습니다. requests는 Root HTML을 200으로 받았으며, Edge는 실제 회사 자료가 포함된 DOM을 렌더링했습니다. 환경 프록시 변수는 없고 WinHTTP는 Direct였습니다. 별도의 사용자 터미널을 직접 관찰한 것은 아니므로 환경이 다르다고 단정하지 않습니다. 확인된 차이는 HTTP 클라이언트와 브라우저 렌더링 방식입니다.

수집기는 빈 HTML shell을 성공으로 처리하지 않습니다. 실제 Notion 블록과 충분한 본문을 요구합니다. View ID(`v=`)를 보존하면서 페이지 ID로 중복을 제거합니다. 스크롤 전후 DOM을 누적해 가상화로 사라지는 블록·링크를 보존하고, 명시적인 펼치기·추가 로드 버튼, 가로·세로 스크롤, iframe/embed URL과 실제 DB 행 ID를 처리합니다. 레코드 URL은 DOM에서 관찰한 UUID로만 구성합니다.

이후 일부 HTML과 필수 JavaScript에 429가 발생했습니다. 200 HTML에 429 JavaScript가 동반되는 경우도 `RATE_LIMITED`로 처리하고, 대기 큐와 서버 cooldown을 저장합니다. Cloudflare challenge 우회, 세션 탈취, 비공개 API 직접 재생은 구현하지 않았습니다. 공개 DOM만으로 숨겨진 View, 전체 Relation, 권한 밖 레코드까지 수집했다고 증명할 수 없으므로 결과는 PARTIAL입니다.

## 구조와 재사용 인터페이스

```text
Root URL -> ScopePolicy -> checkpointed BFS -> ConnectorRouter
  -> public Edge / Notion API / Google exports & APIs / GitHub REST
  -> original + normalized documents in local files and SQLite
  -> model-directed semantic tool loop -> frontier
  -> all-chunk document extraction -> organization and task groups
  -> keyword + embedding + graph retrieval -> eight-field definitions
  -> exact quote checks + independent AI review -> JSON/Markdown/UI
```

- `config.py`: 비밀정보를 출력하지 않는 환경 설정과 기존 모델 설정 호환.
- `api_registry.py`, `api_healthcheck.py`: provider 인터페이스와 실제 기능 검사.
- `knowledge_engine/security.py`: 관찰된 링크에 기반한 범위, DNS/IP 검사, 실제 연결 IP 고정, redirect 검사, 읽기 전용 요청.
- `knowledge_engine/browser.py`: 설치된 Edge를 이용한 공개 DOM 수집. 브라우저 요청에도 DNS 고정과 host/method 제한 적용.
- `knowledge_engine/connectors.py`: Notion blocks/Data Sources/Relation 페이지네이션, 전체 XLSX 탭, Docs, Drive PDF/이미지, 제한된 Calendar, GitHub 원본 파일.
- `knowledge_engine/discovery.py`: BFS, 큐·방문·근거 관계 보존, 실제 OpenAI Function Calling. 활성 도구는 검색·본문·그래프·허용 자료 읽기·큐 등록.
- `knowledge_engine/analysis.py`, `schemas.py`: 청크별 신호 추출, 조직·업무 통합, 8개 필드별 원문 인용, 독립 검토.
- `knowledge_engine/storage.py`, `retrieval.py`, `export.py`: 원본·정규화·캐시·체크포인트, 하이브리드 검색, 실행별 산출물.
- `frontend/app.py`: 실제 SQLite 이벤트·산출물 기반 9개 화면. 가짜 진행률·조직·업무 수치 없음.

새 connector는 `BaseConnector`의 fetch/discovery/metadata 역할을 구현하고 `ConnectorRouter`에 등록할 수 있습니다. 새 LLM adapter는 `LLMProvider`와 `APIRegistry.register`를 사용합니다. `TaskDefinition`과 실행별 JSON은 후속 업무 자동화 입력으로 재사용 가능합니다.

학회 세션 주제는 실제 기능에 대응합니다. Harness/Loop는 권한·예산·체크포인트·모델 도구 반복, 정적·동적 수집은 requests/BeautifulSoup/Edge, RAG는 청크·Embedding·키워드·그래프 조회, Context Engineering은 문서별 추출과 단계별 schema/prompt, Agent Orchestration은 명시적 파이프라인 상태와 역할 분리, 프론트엔드는 Streamlit입니다. MCP와 fine-tuning을 실제 사용했다고 주장하지 않습니다.

## 비용·검증

모델은 기존 `gpt-6.1-terra`와 추론 수준을 유지했습니다. [OpenAI Structured Outputs](https://developers.openai.com/api/docs/guides/structured-outputs), [Function Calling](https://developers.openai.com/api/docs/guides/function-calling), [모델 가격](https://developers.openai.com/api/docs/models/gpt-6.1-terra)을 확인해 SDK와 요청 형식을 적용했습니다. `config/model_pricing.json`은 확인 날짜와 공식 URL을 포함하는 100만 토큰당 가격표입니다. 다른 모델을 선택하면 그 모델의 공식 가격을 설정해야 유료 호출이 진행됩니다.

모든 유료 호출 전에 호출 수·토큰·예상 비용을 보수적으로 예약하고 저장합니다. 실패·타임아웃 요청의 예약은 청구 가능성을 고려해 유지합니다. 요금표가 없는 모델은 호출을 차단합니다. 로그와 결과는 제공자의 청구서가 아닌 로컬 추정치입니다. LLM timeout은 `config/system.json`의 `LLM_TIMEOUT_SECONDS`(현재 180초)로 설정합니다. SDK 자동 재시도는 꺼져 있으며 재개 시 완료된 구조화 응답·임베딩 캐시를 사용합니다. 출력이 잘린 청크는 전체 입력을 자동 재생성하지 않고 작은 단위로 분리하며, 반복 실패 fingerprint와 횟수를 보존합니다.

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m pip check
```

기존 22개 테스트를 보존하고 회귀 테스트를 추가했습니다. 최신 JUnit은 `outputs/test_results_improved.xml`에 있습니다. URL/혼합 DNS/권한·허구 URL·읽기 전용·동의·비용·BFS·인용·200 shell+429 script 외에 긴 Retry-After, 공유 circuit, 페이지네이션·Relation, View 관찰 보존, 가상 행 복구, 민감 행 집계, 실행 잠금, 필드 수정 및 반복 도구 종료를 검사합니다. Mock·오프라인 Edge 결과는 실제 회사 자료의 수집 완료 증거와 구분합니다.

## API 사용량 최적화와 재개

2026-11-28에 기본 30분 프롬프트 캐시 쓰기 단가를 비용 계산에 추가했습니다. 과거 Usage 로그는 쓰기 세부 수치를 저장하지 않았으므로 입력 전체를 캐시 쓰기로 가정해 상한을 재계산했습니다. 과거 이벤트를 덮어쓰거나 실패 예약을 환급하지 않았습니다. 이후 로그에는 캐시 읽기·쓰기 세부 수치와 비용 계산 방식을 저장합니다. 표준 서비스와 기본 캐시 수명 기준으로 요청 전 비용을 예약하며, [재계산 기록](../outputs/cache_write_pricing_reconciliation.json)과 [공식 캐시 가격 설명](https://developers.openai.com/api/docs/guides/prompt-caching)을 구분해 확인할 수 있습니다.

성공한 문서 분석과 업무 분류 배치는 체크포인트에서 재사용합니다. 같은 제목·동일 순서의 본문 블록을 가진 공개 Notion 복사본은 모든 인용문을 확인하고 블록 위치를 대응시켜 재사용합니다. 근거가 일치하지 않으면 재사용하지 않습니다. 원본 URL과 자료는 모두 보존하며 별도 모델 호출이나 독립 검토를 새로 수행했다고 표시하지 않습니다.

업무 근거 조회는 키워드·그래프 검색부터 실행하고, 결과가 없을 때 임베딩을 구축합니다. 기존 임베딩은 캐시에서 재사용합니다. 새 자료가 추가되면 기존 조직 요약·업무 그룹과 새 신호를 통합하고, 달라진 업무 정의만 다시 생성합니다. 동일한 근거의 반복 검토는 중단합니다.

`analyze --local-only`는 회사 자료를 다시 다운로드하지 않는 모드이며, 허용된 공개 자료의 LLM 분석에는 API가 사용됩니다. API 호출 없는 재사용만 하려면 아래 명령을 사용합니다. 부모 Run과 연결된 분석 스냅샷은 같은 승인 예산을 나누며, 병합 전 부모에서 별도 유료 분석을 시작하는 것은 차단합니다.

예산 때문에 다음 요청을 예약할 수 없으면 체크포인트를 저장합니다. 같은 한도의 `analyze` 재실행은 유료 요청 전에 차단하며 CLI 종료 코드는 2입니다. `discover`, 원본 복구 및 `reuse-analysis`는 별도로 실행할 수 있습니다. 예산에 들어오지 않은 후보는 `task_drafts.json/md`에 기존 인용을 모은 보조 초안으로 보존합니다. 목적·범위·담당 부서 등 근거가 부족한 항목은 UNKNOWN이며, 이 초안은 새 LLM 생성·독립 검토 결과로 집계하지 않습니다.

```powershell
# 외부 API 호출 없이 정확히 동일한 자료의 기존 분석을 대응시켜 재사용
.\.venv\Scripts\python.exe main.py reuse-analysis --run-id 20261127T023017_c616a71e
```

`credit_balance_exhausted` / `insufficient_quota`는 일시적 속도 제한과 구분해 `WAITING_FOR_BILLING`으로 저장합니다. 자동 반복 요청을 하지 않습니다. API 계정의 크레딧 또는 사용 한도를 해결한 후에만 `analyze --local-only --retry-api-quota`로 한 번의 재확인을 명시할 수 있습니다. 토큰·비용 상한은 계속 적용됩니다. 채팅 사용 한도와 API 응답은 서로 다른 로그로 확인합니다. [OpenAI 공식 오류 안내](https://developers.openai.com/api/docs/guides/error-codes).

## 현재 제약

저장된 후보의 업무 정의와 검토를 우선할 때는 `main.py analyze --run-id 20261127T023017_c616a71e --synthesis-only`를 사용합니다. 이 모드는 회사 자료 수집과 새 문서 추출을 생략합니다. 분석 범위를 바꾼 경우 기존 근거로 조직과 업무 후보를 한 번 재정리하고, 같은 범위로 재개하면 그 결과를 재사용합니다. 기존 후보 근거를 현재 공개 원문과 대조하고 유효한 인용만 사용합니다. 업무 정의와 독립 검토에는 유료 API를 사용하며 같은 600만 토큰·15달러 상한을 적용합니다. 새 자료와 변경된 자료는 미분석 상태로 남으므로 전체 회사 분석 완료를 의미하지 않습니다.

OpenAI 공식 [비용 최적화 지침](https://developers.openai.com/api/docs/guides/cost-optimization)에 따라 불필요한 요청과 중복 입력부터 줄였습니다. 기존 모델·추론 수준은 유지하며, API 계정의 실제 잔액을 조회한 것으로 표시하지 않습니다. 크레딧 소진 응답은 재시도 없이 저장하고, 로컬 비용 상한은 요청 전 예약으로 별도 관리합니다.

전체 수집은 미완료이며 큐를 보존합니다. 공개 Calendar iCal의 제한된 기간 수집은 실제 성공했습니다. Notion 공식 API·MCP의 인증된 회사 자료 통합 검증, 숨은 DB View/전체 Relation 및 남은 GitHub 자료가 남아 있습니다. Drive의 기존 네 아바타 일러스트는 로컬에서 확인해 업무 분석에서 제외했으며 유료 Vision을 호출하지 않았습니다. PDF와 Vision 인터페이스의 실제 회사 자료 분석은 미검증입니다.

MCP는 공식 Streamable HTTP/PKCE OAuth 클라이언트와 읽기 도구 allowlist를 구현했습니다. `mcp-auth`가 사용자의 정상 Notion 동의 화면을 열며, 성공하면 Windows DPAPI에 토큰을 저장하고 MCP를 활성화합니다. 실제 인증 전에는 `WAITING_FOR_AUTH`입니다. `.env`의 `NOTION_API_TOKEN`이 있으면 공식 API를 우선 사용하고, MCP 활성화 시 MCP를 사용하며, 둘 다 없으면 공개 Edge DOM을 사용합니다. 거부·제한에 따라 다른 Connector로 자동 전환하지 않습니다.

Drive 폴더는 공식 `files.list`의 부모 폴더 범위와 페이지네이션을 구현했습니다. 실제 발견 폴더는 익명 요청에서 Google 로그인으로 이동했고, Google 인증이 없어 폴더 API의 회사 자료 통합 호출은 미검증입니다. Anthropic/Gemini, GitHub Issues/PR 심층 수집, secondary provider 및 자동 충돌 해결은 미구현입니다. 검토는 새 로컬 근거가 있을 때 지정 필드만 수정하고 원문 인용 검사 후 제한적으로 재검토합니다. 미수집 원문은 Frontier에 보존하며 새 자료 없는 반복을 중단합니다. 임베딩은 SQLite 캐시와 실행 중 메모리 인덱스를 사용합니다. 인용 존재와 의미적 지지를 구분합니다.

사용자 승인에 따라 기존 수집 Run과 분석 스냅샷을 합산한 토큰 상한은 600만, 추정 비용 상한은 15달러입니다. 실패·결과 미확인 요청의 예약량도 상한에 포함합니다. 모델명과 추론 수준은 기존 값을 유지합니다. 진행 중 분석 스냅샷은 `outputs/extraction_snapshot.json`으로 확인하며, 부모 Run에 쓰는 수집 프로세스와 스냅샷 분석이 모두 종료된 뒤 `python tools/extract_snapshot.py --merge`로 원본 hash가 일치하는 결과만 병합합니다. 스냅샷에 포함되지 않은 새 자료는 미분석 상태로 남습니다.

현재 폴더는 Git 저장소가 아니었습니다. `.gitignore`에 인증·원본·출력·로그·가상환경을 제외했지만, 존재하지 않는 Git 이력에 대한 검사나 원격 업로드는 수행하지 않았습니다. 이후 저장소를 만들거나 업로드할 때 민감 파일의 실제 추적 여부를 확인하세요.


## 부서별 업무 정의 중심 실행 (2026-11-29)

현재 설정은 `TASK_FOCUS_MODE=true`, `NOTION_MAX_LINK_DEPTH=3`, 합산 600만 토큰·추정 15달러입니다. Root는 0단계이며 실제 관찰한 링크의 최단 경로로 1·2·3단계 Notion 페이지까지 분석합니다. 페이지마다 저장된 최초 depth 값이나 AI 추론 관계로 범위를 넓히지 않습니다. 범위 밖 원본은 보존하고 분석·검색·근거에서 제외합니다. 외부 자료는 허용된 페이지에서 연결된 자료만 사용합니다.

기존 문서 분석이 있으면 `analyze`는 이를 재사용해 후보 통합·수정과 부서별 8개 항목 재정의를 우선합니다. 기존 정의·검토는 이력에 남습니다. 자료 재수집은 `discover`로 분리하며, Root 전체를 다시 내려받을 필요가 없습니다.

```powershell
.\.venv\Scripts\python.exe main.py analyze --run-id 20261127T023017_c616a71e --synthesis-only
```

화면의 **Department Task Inventory → 업무 수정·통합 후 재정의**에서 하나의 업무를 수정하거나 여러 업무를 합칠 수 있습니다. 요청 내용은 편집 방향이며 사실 근거가 아닙니다. 재정의와 독립 검토에는 기존 API를 사용하고 승인 예산을 적용합니다. 잘못된 인용이 생성되면 기존 정의를 유지합니다.

```powershell
.\.venv\Scripts\python.exe main.py redefine --run-id 20261127T023017_c616a71e --task-ids <업무ID1> <업무ID2> --instruction-file <UTF8요청파일>
```

수집 완전성은 범위 안에서만 해석하며, 전체 회사의 모든 자료·업무를 검증했다는 뜻은 아닙니다. 근거가 부족한 항목은 UNKNOWN과 검토 필요 상태를 유지합니다.

업무 중심 모드에서는 정의와 독립 검토를 최대 3개 요청씩 처리합니다. 8개 항목을 함께 검토하고, 동일 근거의 자동 수정·재검토 반복 대신 지적사항을 저장한 뒤 선택한 업무를 재정의합니다. 정의 입력에는 인용 자료의 실제 제목·URL을 함께 제공합니다. 인용 위치 오타는 같은 원문의 정확한 문구와 유일한 가장 짧은 일치 블록으로만 보정하며, 의미적 지지는 별도 검토합니다.


## 업무 자동화 진단 및 실행 에이전트 (2026-11-30)

「사내 AI 정기 교육 및 실습 운영」 상세에서 **AI 대체 평가 / 시험 실행 / 로컬 시연 게시판 / 실행 기록·비교**를 사용할 수 있습니다. 기존 정의와 수집 결과를 보존하며, 실행은 저장 원문의 명시된 표를 로컬에서 검증해 공지를 저장합니다. 원문만 쓰는 11회차는 교육 시각 미확인으로 보류하며, 팀 시연시간 10:00~18:00을 적용하는 모드와 전체 합성 시연 모드는 별도로 표시합니다. 재수집·유료 분석은 실행하지 않습니다. [실행 방법·검증·남은 입력](../EDUCATION_MVP.md)을 확인하세요.

2026-11-30 추가: 대상 교육 업무 상세에 **진행 단계·업무 재설계**, 동일 범위 실측 비교, **조직·비용 효과** 탭을 연결했습니다. 실측과 업무량 가정이 있을 때만 잔존 시간·비용 차이·업무량 환산 인력을 계산하며, 실제 인원 감축은 미판정으로 유지합니다. 전체 153개 테스트 통과. 자세한 상태와 계산 범위는 [EDUCATION_MVP.md](../EDUCATION_MVP.md)를 확인하세요.

팀 시연시간은 **10:00~18:00(Asia/Seoul)**으로 설정했습니다. 시험 실행의 **저장 자료 + 팀 시연시간** 모드에서 사용하며 공지와 보고서에 팀 설정임을 표시합니다. 원문의 공식 교육 시각을 확인한 것으로 취급하지 않습니다.

**비교 예시** 탭에서 시간·비용 개선, 품질 저하, 검토 부담 증가, 일부 미측정의 합성 사례 4개를 확인할 수 있습니다. 예시는 실제 실측 테이블과 분리하며 JSON에도 가상 데이터임을 표시합니다. 전체 테스트 163개 통과. 실제 측정 절차는 같은 탭과 [구현 안내](../EDUCATION_MVP.md)에 있습니다.

**실제 비교 실험** 탭을 추가했습니다. 고정된 입력으로 수동 공지 작성과 자동화 결과 검토를 단계별로 측정하고, 같은 8개 기준의 사용자 검수와 함께 기존 비교 기록으로 저장합니다. 일시정지·임시저장·재진입을 지원하며, 버튼 구간 시간과 실제 사람 활동에 대한 사용자 확인을 구분합니다. 자세한 범위는 [구현 안내](../EDUCATION_MVP.md)에 있습니다.

**모델 공지 초안** 탭을 추가했습니다. 기존 모델이 공지 문장·구성을 작성하고, 서버가 확인된 사실을 삽입·검증한 뒤 사용자 검토 후 로컬 게시합니다. 기존 공지는 덮어쓰지 않습니다. 기존 예산·캐시·사용량 원장을 공유하며 실제 유료 실행은 별도 버튼에서만 가능합니다. 개발 검증은 오프라인 대역으로 진행했고 실제 모델 호출은 하지 않았습니다. 전체 196개 테스트 통과. 자세한 검증 범위는 [구현 안내](../EDUCATION_MVP.md)를 확인하세요.


2026-12-01: **비교 결과 요약·교육 자동화 API 비용 원장·HTML 보고서**를 추가했다. 입력 출처와 실제/합성 관측을 구분하고, 품질 저하·시간/비용 증가·미측정 항목을 설명한다. 요청 ID로 생성 비용 중복을 방지하며 실패·미확정 비용을 0으로 바꾸지 않는다. **조직·비용 효과**에서 읽기 쉬운 HTML 보고서를 다운로드할 수 있다. 전체 **213개 테스트**와 격리된 합성 DB의 브라우저 검증이 통과했다. 유료 모델 호출은 수행하지 않았다. [사용 순서와 검증 근거](../EDUCATION_MVP.md)를 참고한다.


**예외 대응 검증** 탭에서 현재 회차의 정상 게시·중복 방지·필수 자료 누락·다른 회차 혼입·근거 변조·일정 충돌·저장 실패를 격리된 메모리 게시판으로 시험할 수 있다. 12개 코드 검증 사례이며 실제 사람 실측에 합산하지 않는다. 입력이 부족한 사례는 시험하지 않음으로 남긴다. 전체 **223개 테스트 통과**. [검증 범위·사용법](../EDUCATION_MVP.md)을 참고한다.
