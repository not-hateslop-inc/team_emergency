# 측정·평가 방법

모든 노동시간은 초, 조직 업무량은 시간/년, 업무량은 건/년으로 관리한다. 통화를 섞어 합산하지 않는다. 자료가 없으면 null/UNKNOWN이며, 0이라는 측정값과 구분한다.

## 기준 데이터

직접 입력은 USER_PROVIDED, 실제 타이머는 MEASURED, 기존 로그는 RECORDED, 가정은 ESTIMATED, 테스트는 SIMULATED로 기록한다. 추정·합성값이 포함된 기준을 실측으로 승격할 수 없다. 작업자 별칭·역할·구간별 노동시간을 저장하며 동일 작업자의 겹친 타이머는 이중 합산하지 않는다. 여러 작업자의 노동시간 합과 전체 경과시간은 다르다.

아래는 **형식 설명용 가정**이다. 실제 회사 기준 기록으로 제공하지 않는다. CSV/Excel은 `record_json` 열 하나에 이 형태의 JSON을 한 행씩 넣는다. Excel은 2MB 업로드/20MB 압축 해제 한도로 읽으며 신규 라이브러리를 설치하지 않는다.

```json
{
  "elapsed_seconds": {"value": null, "unit": "seconds", "evidence_type": "UNKNOWN"},
  "annual_volume": {"value": null, "unit": "cases/year", "evidence_type": "UNKNOWN"},
  "labor": [],
  "hourly_rates": {},
  "currency": "KRW",
  "direct_cost": {"value": null, "unit": "KRW", "evidence_type": "UNKNOWN"},
  "evidence_type": "USER_PROVIDED",
  "method": "입력자가 실제 기록과 측정 방법을 적을 것",
  "source_ids": []
}
```

양적 근거는 값, 단위, 출처 ID, 방법, 기간, 표본 수, 가정, 신뢰 범위, 기록일과 버전을 지원한다. 사용자 직접 입력만으로 최종 자동화 검증을 통과시키지 않는다.

## STEP 04

`config/automation.json`에서 30/25/20/15/10% 가중치, 세부 기준, 0/50/100 anchor, 후보 임계값을 관리한다. 각 criterion은 score(0–100 또는 null), evidence_type, rationale, source_ids를 받는다. 로컬 원본으로 직접 확인되는 디지털 입력·접근성 등만 자동 기입한다. 의미 판단과 경제성은 근거가 없으면 미확인이다.

어느 항목이 미확인이면 종합 확정 점수를 만들지 않는다. 알려진 점수와 미확인 범위로 하한·상한 및 가중 확보율을 계산한다. 가중치 ±20% 민감도는 **가정 범위**이지 실험의 통계 신뢰구간이 아니다. 필수 승인/미해결 고위험은 완전 자동화 후보를 차단한다. PARTIAL 원본을 완전 자동화 후보로 승격하지 않는다.

## STEP 06

사례 등록 시 입력 해시·출처 버전·요구사항·품질 정책·활동 범위를 고정한다. DEVELOPMENT / VALIDATION / FINAL 간 같은 입력 해시는 거부한다. 실행 도구에는 입력만 전달하고 정답은 평가 단계에서 사용한다. 최종 평가 자료는 자동 프로토타입 수정에 사용하지 않는다.

측정 record는 input_hash, elapsed_seconds, labor, rates, currency, direct_cost, api_cost, compute_cost, external_cost, storage_cost, evidence_type, status, method, operating_conditions를 포함한다. 누락 비용을 0으로 채우지 않는다. 도구 실행에서 측정하지 못한 준비·실사용 노동은 미측정으로 명시한다.

품질은 exact / numeric tolerance / classification micro Accuracy·Precision·Recall·F1 / human rubric / 별도 LLM rubric을 지원한다. 게이트에는 독립 검토자와 근거가 필요하다. 총점이 높아도 치명 오류·필수 결과 누락·권한/민감정보 gate 실패면 불합격이다. gate 미확인은 완료 미확인이다. LLM 검토는 인간 검증으로 표시하지 않으며, 최종 검증 승격에는 사람 확인이 추가로 필요하다.

실패 비용과 시간은 버리지 않는다. AI_ONLY의 인간 개입은 독립 정상 완료로 집계하지 않는다. 정상 출력 0건이면 정상 완료당 비용은 null이다. 에스컬레이션은 안전한 예외 처리일 수 있어도 독립 업무 완료는 아니다.

평균·중앙값·표준편차·P90/P95·최소·최대·표본 수, 사례 단위 Wilson 신뢰구간, 사례별 반복 평균으로 paired bootstrap을 계산한다. 동일 사례 반복 횟수는 독립 표본 수가 아니다. 통계 seed와 반복 수를 결과에 저장한다. 입력 빈도 가중 지표와 원시 표본 지표를 구분한다.

검증 판정에는 FINAL, 실제 기록/측정, 동일 통화·버전·조건, 최소 사례 수, 정상 완료율 하한, 품질 비열등성, 비용·노동 절감 신뢰구간 하한, 필수 게이트가 필요하다. 초기 30사례는 목표일 뿐 자동 통과 기준이 아니다. 비용/품질 누락은 INSUFFICIENT_VALIDATION이다.

## STEP 07

연간 노동 = 연간 건수 × 건당 노동초 / 3600. 필요 FTE = 역할 노동시간 / 역할 유효시간이며 최소·피크 운영 조건을 별도로 적용한다. 업무 전체와 활동 효과를 더하지 않는다. 활동 중복이면 계산을 거부한다. STEP 03에서 이름을 합쳤다는 이유로 절감 효과를 생성하지 않는다.

역할 capacity 입력은 role, department, workdays, hours_per_day, leave_training_hours, fixed_hours, utilization, reserve_fraction, minimum_fte, available_fte, peak_fte, source를 지원한다. 역할 호환성은 기록하지만 미검증 직무를 자동 통합하지 않는다.

비용 옵션은 currency, baseline_operating_cost, management_cost, infrastructure_cost, maintenance_cost, other_operating_cost, deployment_cost, realizable_cash_saving을 Quantity로 받는다. 관리 노동시간은 management_labor의 department/role/annual_hours로 받는다. 관리 노동의 화폐 비용은 management_cost에 **한 번만** 넣는다. 인건비 감소가 현금 지출 감소라는 가정을 하지 않는다.

순운영절감 = 기존 연간 비용 − 변경 연간 비용. 첫해 편익 = 순운영절감 − 구축비. 월 순절감이 양수일 때만 투자 회수 개월을 계산한다. 실제 회사에서는 현재 인건비·빈도·인간 실측·검증 결과가 없어 계산하지 않는다.

가정 목표와 변동 범위는 EXPLORATORY_ASSUMPTIONS에만 허용한다. 입력의 ±20% 민감도 결과는 통계 CI와 분리한다. 검증된 전체 업무 범위의 FINAL 실험이 없으면 인간 수행을 유지한다.


## 발표용 가정 시간과 실측 분리

일반 비교 화면의 가정 시간 예시는 별도 설명 기능이다. 표시를 켠 경우에만 Codex가 정한 예시 분 단위 값과 사용자의 변경값을 계산한다. 실제 노동시간의 기준 데이터로 등록하거나 품질·비용·조직 시나리오로 전달하지 않는다. 다운로드는 `SIMULATED_HUMAN_TIME`이며 실제 수행·회사 관측은 false다. 보조 작업 범위와 연결된 실제 도구 시간은 가정된 사람 시간과 분리해 표시하고, 음수 차이와 미측정도 보존한다.


## 실행 전 예시 선택과 검토 이력

일반 UI의 세 사람 수행 예시는 SIMULATED 기준이다. 수동 사람 시간과 도구 사용 시 사람 준비·검수 시간을 먼저 정하고 가정 차이를 계산한다. 실제 프로그램 경과시간은 실행 후에만 표시한다. 비용·품질·실제 노동 절감은 예시로 채우지 않는다. 예시 조건을 선택했다는 사실과 그 수치가 실측이라는 주장을 구분한다.

평가는 실제 도구 지원과 예시의 판단/검수 조건을 함께 본다. 예시 변경은 이전 평가·실행 선택을 재사용하지 못하게 한다. 개별 시험의 가정·평가·선택 기록을 연결해 당시 조건으로 비교하며, 다른 예시나 과거 자동 실행과 합쳐 성과를 만들지 않는다. 검토자 인증·실제 승인권한을 구현한 것은 아니다.
