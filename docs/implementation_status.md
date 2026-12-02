# 구현 체크포인트 — 2026-12-02

> **현재 상태:** 아래는 초기 확장 시점의 이력이다. 이후 번호·개발용 입력을 제거한 사용자 화면으로 교체하고, 22개 업무의 확정 O/X·최종 수행 방식과 80개 실제 보조 실행을 연결했다. 일부 활동 자동화 19개, 사람 수행 유지 3개이며 전체 테스트 163개가 통과했다. 최신 근거와 한계는 [사용자 화면 검증](guided_validation.md)을 기준으로 한다.

기존 STEP 01–03 재수집·재분석 없이 STEP 04–07 확장을 구현했다. Python 3.14/SQLite/Streamlit 및 기존 라이브러리를 사용한다. 신규 라이브러리와 신규 유료 API 호출은 0이다.

## 실제 결과

- 기존 업무 22개·활동 433개 연결. 원래 업무·자료·환경설정·API 사용량의 hash/내용 보존 검사 통과.
- 사전 평가 22업무와 433활동. 직접 관찰 가능한 입력 특성만 자동 반영. 가중 데이터 확보율 약 5%, 확정 평가 0개, 전부 INSUFFICIENT_DATA.
- 현재 유효 프로토타입 4종: 자료 점검, 재무 시트 검증, 인수인계 점검, 일정 집계.
- 저장된 원자료를 입력으로 4종 실제 프로세스 실행 성공. 코드·명세 변경 전 이력은 별도 보존하고 STALE 처리.
- 실제 저장 자료 기반 VALIDATION 사례/실험/비교 기록 4종 연결. 정답·독립 품질 검토·인간 실측·컴퓨팅 단가가 없어 업무 대체는 INSUFFICIENT_VALIDATION.
- 기본 조직 시나리오 4종 저장. 빈도·인간 기준·역할 인건비·검증 비교가 없어 실제 회사 FTE/절감은 null.
- 합성 fixture E2E에서 사전 평가→워크플로→측정→비교→조직 계산 연결을 검사. 실제 회사 기록에는 fixture 데이터를 쓰지 않음.

## 구현 모듈

`knowledge_engine/automation/`: schemas, repository/migration, snapshots, assessment, tools, validation, sandbox, workflow, reporting.

`knowledge_engine/benchmarking/`: baseline/CSV/XLSX/timer, experiment/dataset/quality/compare, metrics/statistics, optional semantic_review.

`knowledge_engine/organization/scenario.py`: 연간 노동·역할 FTE·운영 제약·비용·회수기간·의존성·가정 민감도.

`frontend/automation_workspace.py`: 실제 입력/실행/검토/이력/내보내기 화면. 기존 simple_app에 작업 공간 선택만 추가. 기존 2개 핸드북 동작 유지.

`tools/automation_mvp.py`, `validate_transition_mvp.py`, `validate_transition_browser.py`: 실행·재현·실제 데이터 보존·화면 검증.

기존 수정 파일은 이번 확장 기준 README.md와 frontend/simple_app.py이며, 작업 전에 존재한 다른 Git 변경은 보존했다. 원본 인증·모델·추론 수준 설정을 수정하지 않았다.

## 남은 조건과 한계

- 실제 인간 작업 사례·역할별 시간·연간 빈도·단가·독립 검토가 필요하다. 이를 대신하는 가짜 비교 수치를 만들지 않았다.
- 원본 Run은 WAITING_FOR_BUDGET. 유료 초안/LLM judge adapter는 구현했으나 실제 유료 통합 검증은 차단 상태다.
- 네 가지 실증 도구는 결정론적 보조 활동이다. 비정형 업무의 일반적인 수행 능력, 업무 전체 자동화, 최신성/회계 적정성은 검증하지 않았다.
- 분류/회고의 새로운 의미 해석은 기존 분석 재사용 또는 허용된 LLM 작업이 필요하다. 정확 일치 집계는 의미 분류로 표시하지 않는다.
- 실제 외부 시스템 변경·게시·결제·채용 결정·개인별 감축 대상 선정은 수행하지 않는다.
- 조직 통합은 공통 역할 검토 제안과 검증된 방식 선택을 제공한다. 역할 재배치의 실제 권한·전문성·시간 중첩이 없으면 확정하지 않는다. 전역 최적화/대기열 스케줄링은 구현 범위가 아니다.
- 로컬 신뢰된 도구의 프로세스·메모리 제한이지 임의 코드 실행용 완전한 보안 샌드박스가 아니다.
- 패턴 마스킹은 완전한 DLP가 아니다. 내보내기는 원본 본문·인증정보를 제외하고 결과물 포함 시 별도 선택을 받는다.

## 재개

데이터를 등록한 뒤 같은 업무 버전을 선택하여 평가와 비교를 이어간다. 모델이나 기존 전체 분석을 다시 실행할 필요가 없다. 최신 업무/활동/프로필/인용 원본 또는 도구 코드가 바뀌면 영향받은 버전을 STALE로 전환한다. 최종 평가 사례를 개발용 데이터로 재등록하는 것은 차단한다.

실측 기록이 확보되면 FINAL 사례·품질 정책·활동 범위를 먼저 확정하고 동일 입력에서 HUMAN_ONLY / AI_ONLY / HUMAN_AI_HYBRID를 독립 측정한다. 측정 및 품질 조건을 충족한 전체 업무만 실제 조직 시나리오에 반영한다.
