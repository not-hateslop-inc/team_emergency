# 업무 전환 확장 구조

기존 `runs/sources/cache/events/source_versions/request_services`, `Store`, 업무 ID와 활동 ID를 보존한다. 수집·업무 재정의를 실행하지 않고 기존 분석 결과를 읽는다. 원본 `.env`, 모델과 reasoning 설정, 승인 예산은 유지한다.

```mermaid
flowchart TD
  A[기존 업무·활동·원문 버전] --> B[불변 업무 스냅샷]
  B --> C[활동·업무 사전 평가]
  C --> D[검토된 도구 DAG]
  D --> E[읽기 전용 프로세스 실행]
  F[인간 기준·작업자별 타이머] --> G[동일 사례 비교]
  E --> G
  G --> H[품질 gate·사례 단위 통계]
  H --> I[검증된 방식만 조직 시나리오에 반영]
  B --> I
```

## 저장

`extension_migrations`에 버전을 기록하고 트랜잭션으로 추가한다. 기존 테이블은 변경하지 않는다.

- `extension_records`: immutable, fingerprint로 중복 방지. 실행 중 checkpoint와 상태는 같은 실행 레코드 안에서 갱신.
- `extension_links`: 결과→실험→실행→프로토타입→평가/업무 버전 추적. 양쪽 FK.
- `extension_active_tasks`: 현재 업무 ID와 스냅샷 연결.
- `automation_*` typed views: task/activity snapshots, baselines, measurement records, assessments, prototypes, steps, datasets/cases/runs, executions, metrics, reviews, risks, capacities, scenarios/results, audit events 등 21개 논리 엔티티.

문서 본문은 복제하지 않는다. 업무·보충 프로필·활동의 최소 불변 정의와 원본 ID/해시를 보존한다. 이전 버전은 삭제하지 않는다. 업무·프로필·검토·활동·인용 원본 변경을 실행 전 확인하며, 영향받은 후속 결과만 STALE로 표시한다.

## 실행 및 보안

`automation/workflow.py`는 임의 코드를 실행하지 않는 allowlist DAG 해석기다. 선후행, 조건 분기, 최대 3개 독립 로컬 도구 병렬 실행, 제한 재시도, 승인 대기/재개, 단계별 checkpoint를 지원한다. OS RunLock과 요청 식별자로 중복 실행을 막는다.

검토된 로컬 함수만 별도 프로세스에서 실행한다. 512MB 프로세스 메모리 제한(Windows Job Object / POSIX resource), 프로세스 종료 기반 시간 제한, 입력·출력·문서 크기 제한을 적용한다. 도구에는 경로/키/DB 연결을 넘기지 않으며 네트워크 소켓을 차단한다. 이는 신뢰된 도구의 오류를 제한하는 장치이며 임의의 악성 코드를 안전하게 실행하는 보안 경계로 사용하지 않는다.

`llm_draft`와 별도 의미 검토는 기존 `OpenAIProvider`를 재사용한다. 기존 workspace Run 예산과 잠금을 그대로 적용하며 신규 Run을 만들어 우회하지 않는다. 원본 WAITING_FOR_BUDGET이면 호출 전에 차단한다. 표준 실행은 외부 호출 0회다. 실패 예약도 원본 ledger에 남고 실행 비용에 반영한다.

## 실제 도구 범위

- library_audit: 기존 문서 분류·해시 중복 후보. 새 의미 분류/최신성 확정 아님.
- finance_audit: 기존 시트의 테이블·열 합계·기록 합계 차이·중복 후보·지정 필수값. 회계 적정성 인증 아님.
- handover_audit: 기존 절차·담당 역할·미확인 항목의 체크리스트. 실제 미완료 작업을 추측하지 않음.
- calendar_audit: 저장 일정 ID+시작 시각 중복 제거·기간 집계.
- feedback_audit: 제공된 응답의 정확 일치 집계. 의미적 주제 분류는 확정하지 않음.
- 계산·형식 검증·정책 literal 검사·문서 diff·검색·보고서·CSV/JSON 도구.
- llm_draft: 공개 근거 기반 초안과 사람 승인. 현재 예산 상태에서 실증 차단.

위 도구들은 기존 업무의 일부 보조 활동이다. 업무 전체 대체로 판정하지 않는다. 조직 계산은 모든 활동을 명시적으로 포괄한 최종 비교 실험만 소비한다.

## 조직 엔진

원래 방식, 보수적 AI, 협업, 통합 조직 검토, 별도 가정 시나리오를 제공한다. 검증되지 않은 방식은 사람 수행을 유지한다. 기록된 빈도와 노동시간 없이는 회사 총량을 생성하지 않는다. 역할별 유효시간·가동률·운영 여유·최소/피크/가용 FTE를 적용한다. 후보 비용, 노동시간, 예산 및 역할 용량을 확인하는 결정론적 선택이다. 전역 최적해를 증명하지 않는다.

부서 통합은 공통 역할의 검토 제안까지 제공한다. 전문성·권한·시간 중첩의 실제 자료가 없는 상태에서 역할을 임의로 합치지 않는다. DAG critical path는 의존성과 시간 자료가 있을 때만 계산하며 인력 대기열을 포함한 전체 스케줄 최적화는 아니다.
