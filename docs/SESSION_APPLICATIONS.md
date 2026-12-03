# 교육 세션 → 프로젝트 적용 근거

확인일: 2026-12-03. [사용자가 제공한 정기 교육 세션 목록](https://royal-voice-d1c.notion.site/40e75c7c556282c195b9016a14acd2af?v=c6375c7c556282cc92c008052e41ed18)을 기준으로 실제 코드와 대응했다. 목록에는 여러 반기·개정판이 있어 아래 표는 **개별 페이지 속성에서 확인한 2026 하반기 세션명·EDU-ID**를 사용한다. 팀원의 실제 수강·이수 여부를 증명하는 기록은 아니다.

기존 README·plan.md는 RAG / LLM Agent / 평가라는 개념으로만 묶었다. 아래 기록은 정확한 교육 자료와 프로젝트의 구현·검증 범위를 연결한다. 교육 실습의 모든 코드나 라이브러리를 그대로 사용했다는 뜻은 아니다.

## 발표에서 강조할 적용

| 세션 원문 | 적용한 원칙 | 이 프로젝트의 구현 | 근거·검증과 한계 |
|---|---|---|---|
| [Context Engineering과 RAG · EDU-2026-H2-05](https://royal-voice-d1c.notion.site/ca075c7c5562831e928f8144833cf9d5) | 모델에게 필요한 근거를 제한해 주고 구조화된 결과·출처를 남김 | 위치를 유지하는 원문 분할, 관련 근거 검색, JSON 스키마 기반 문서 분석·업무 정의, 인용 검사. 요약된 신호·변경분 재사용으로 컨텍스트를 관리 | [retrieval.py](../knowledge_engine/retrieval.py), [analysis.py](../knowledge_engine/analysis.py), [schemas.py](../knowledge_engine/schemas.py), [test_harness.py](../tests/test_harness.py). 임베딩은 설정·예산에 따른 선택 경로이며 검색 품질 우월성은 미검증 |
| [Harness·Loop Engineering과 최소 Agent Loop · EDU-2026-H2-03](https://royal-voice-d1c.notion.site/6c175c7c55628214b66d81709a8b5aa5) | 실행의 종료·실패 처리·예산·권한·Trace를 코드로 통제 | 기존 모델 예산과 중단 상태 유지, 허용 도구·격리 실행·timeout, 실행 전 사람 확인, 조건 변경 시 재검토, 중복 방지와 실행 기록 | [providers.py](../knowledge_engine/providers.py), [workflow.py](../knowledge_engine/automation/workflow.py), [adoption.py](../knowledge_engine/automation/adoption.py), [test_adoption_flow.py](../tests/test_adoption_flow.py), [test_transition_mvp.py](../tests/test_transition_mvp.py). 제어 원칙을 자체 워크플로에 적용했으며 일반 선택 시험은 모델이 매 단계 행동을 고르는 자율 Loop가 아님 |
| [Agent 평가와 LLMOps · EDU-2026-H2-10](https://royal-voice-d1c.notion.site/d7a75c7c5562829fb88a01f5627f0cad) | 결과·과정·운영 지표를 구분하고 실패·변경 후 회귀를 확인 | 인용·필수값·회차·출력 범위 검사, 평가만 할 때 도구 미실행·확인 후 1건 실행·중복 방지 검사, 프로그램 시간과 기록 보존. 시간·품질·비용 가정은 실측과 별도 저장 | [test_adoption_flow.py](../tests/test_adoption_flow.py), [test_planning_analysis.py](../tests/test_planning_analysis.py), [test_education_verification.py](../tests/test_education_verification.py), [브라우저 검증](../tools/validate_review_first_browser.py). 전체 359개와 이후 관련 62개 회귀 통과 기록은 실제 AI 답변 정확도·가정한 통과율의 실증이 아님 |

## 부분 적용·개발 과정에서 사용

| 세션 원문 | 실제 적용 | 적용하지 않았거나 별도 확인할 부분 |
|---|---|---|
| [개발환경 세팅과 AI 개발 기초 · EDU-2026-H2-02](https://royal-voice-d1c.notion.site/cb975c7c556282e58d910105612d43bd) | 가상환경·의존성, .env/.env.example/.gitignore 구분, 기존 LLM API·usage 기록, 작업 브랜치·PR 검토로 협업. [환경 예시](../.env.example), [의존성](../requirements.txt), [설치 안내](../GITHUB_SETUP.md) | 해당 실습의 Fork·Conda 환경을 그대로 사용했다는 주장은 하지 않음. 별도 프로젝트의 AGENTS.md나 코딩 도구의 Skill 사용을 제품 자체 기능으로 세지 않음 |
| [웹 크롤링과 Playwright MCP · EDU-2026-H2-04](https://royal-voice-d1c.notion.site/cde75c7c556282cb8e2d01cf2148bcea) | 정적/동적 자료를 구분하고 실제 DOM을 읽는 Playwright 코드 수집과 정적 파싱을 사용. [browser.py](../knowledge_engine/browser.py), [discovery.py](../knowledge_engine/discovery.py), [브라우저 검증 도구](../tools/validate_review_first_browser.py) | 크롤링·Playwright 코드 방식의 적용. Playwright MCP가 일반 시연의 수집 경로라고 설명하지 않음. [Notion MCP 어댑터](../knowledge_engine/mcp_connector.py)는 별도 구현이며 인증 연결 성공을 이번에 검증한 것이 아님 |
| [RAG 품질 개선: Hybrid Search·Reranker · EDU-2026-H2-06](https://royal-voice-d1c.notion.site/f1775c7c5562825a90570133637d4d24) | 키워드·벡터·관계 검색을 함께 활용한다는 접근을 부분 적용. [retrieval.py](../knowledge_engine/retrieval.py)는 단어 일치 점수 + 선택적 cosine 점수 + 그래프 확장을 구현 | 교육의 BM25·RRF·Cross-Encoder Reranker를 구현한 것은 아님. Recall@3·MRR 개선 실험도 이번 검증에서 수행하지 않았으므로 검색 정확도 향상을 수치로 주장하지 않음 |
| [LLM Agent 미니 해커톤 · EDU-2026-H2-11](https://royal-voice-d1c.notion.site/91175c7c5562838a8bd001353097d3a7) | 종료·사람 확인·Trace·평가·README 시연을 갖춘 MVP라는 구성의 참고 자료 | 이 자료에 적힌 다른 팀의 성과나 평가 점수를 우리 프로젝트 실적으로 사용하지 않음. 라이브 시연은 저장된 AI 정의와 로컬 도구 실행 |

## 사용했다고 발표하지 않을 것

- LangChain·LangGraph의 AgentExecutor/StateGraph: 현재 프로젝트는 자체 파이프라인·워크플로이며 해당 프레임워크를 의존성으로 사용하지 않는다.
- BM25·RRF·학습된 Reranker: 현재 키워드/벡터 점수 결합을 이 알고리즘들과 혼동하지 않는다.
- Hugging Face 모델 학습·Fine-tuning·LoRA·GPU 효율 학습: 이번 구현의 학습·튜닝 성과로 제시하지 않는다.
- Docker/Kubernetes 운영 배포: 교육용 Docker 실습 저장소를 읽기 자료로 사용한 것과 제품을 컨테이너로 배포한 것은 다르다.
- 실제 LLM-as-a-Judge 품질 검증·멀티 에이전트 운영·인력 감축 실증: 선택 경로·초기 모듈·가정 계산의 존재만으로 완료라고 하지 않는다.

## 발표 멘트 예시

“Context Engineering과 RAG에서 배운 원칙으로 회사 자료를 나누고, 관련 근거를 찾아 AI가 업무 정의를 만들도록 했습니다. Harness에서 배운 종료·예산·승인·기록 원칙은 실행을 통제하는 코드에 적용했습니다. 평가와 LLMOps에서는 결과뿐 아니라 어떤 도구를 언제 실행했는지와 실패·시간 기록도 확인하도록 했습니다. LangGraph나 Reranker를 썼다는 뜻은 아니고, 필요한 원칙을 자체 워크플로로 구현했습니다.”

발표에서는 README의 AI 입력/출력 표 → 앱의 저장된 업무 정의 → 평가·선택 실행 → 가정/실측이 분리된 보고서 순서로 근거를 보여준다. 유료 재분석이나 모델 초안 호출은 이번 확인에서 실행하지 않았다.

## 자료 확인 방법

Notion 커넥터로 데이터베이스 구조와 연결된 개별 세션 원문 7개를 확인했다. 외부 워크스페이스의 데이터베이스 행 조회는 접근 제한이 있어, 기존 로컬 수집 본문(2026-11-27 수집)에서 후보 링크를 찾고 개별 공개 원문을 재조회해 명칭·EDU-ID를 확인했다. 목록 전체를 완전히 재수집하거나 모든 강의를 이수한 결과로 해석하지 않는다. 원문과 수집 자료는 수정하지 않았다.
