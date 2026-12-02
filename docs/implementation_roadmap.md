# STEP 04–07 확장 구현

> 아래 표는 초기 확장 이력이다. 현재는 일반 사용자 화면과 저장 자료 기반 확정 운영 판정까지 구현·실행했다. [최신 검증](guided_validation.md): 업무 22개·활동 433개, 실제 보조 실행 80개, 테스트 163개 통과. 인간 실측이 필요한 노동시간·인건비 계산은 제외하되 모든 업무의 최종 수행 방식은 확정했다.

2026-12-02 시작. STEP 01–03을 재실행하지 않고 기존 SQLite와 업무·활동·문서 ID를 재사용한다.

| Phase | 범위 | 시작 상태 |
|---|---|---|
| 0 | 실제 코드·자산·예산 확인, SQLite backup | TESTED |
| 1 | 버전 스냅샷·근거·측정·추가 DB migration | TESTED |
| 2 | 활동·업무 사전 평가, 정보 부족·위험 차단 | TESTED; 실제 22업무 입력, 확정 점수는 자료 부족 |
| 3 | allowlist DAG 실행과 실제 자료 점검 도구 | REAL_DATA_VALIDATED: 저장 자료 4종 점검; 유료 초안 BLOCKED |
| 4 | 인간 기준·실험·품질 gate·통계 | TESTED; 실제 도구 계측, 인간 비교 BLOCKED |
| 5 | 잔존 노동·역할 FTE·시나리오·경제성 | TESTED; 기업 실제 FTE/절감 BLOCKED |
| 6 | 기존 핸드북 보존, 확장 UI·CLI·내보내기 | TESTED: AppTest 6화면, Edge 5개 신규 메뉴 |
| 7 | 회귀·통합·실제 저장 자료 실증 | TESTED; 상세 validation_report 참조 |

원본 Run은 WAITING_FOR_BUDGET이다. 이를 해제하지 않으며 기본 개발·실증은 유료 API 0회로 수행한다.
실측 인간 기록 부재에 따른 비교·현금 절감 미확인과 기능 구현 상태는 구분한다.
원본 백업: `data/backups/step04_07/knowledge_before.sqlite`.
기준 측정: `outputs/extension_baseline.json`. 신규 자료는 기존 원본의 ID/해시를 참조한다.
