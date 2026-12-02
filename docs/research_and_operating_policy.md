# 저장 자료 기반 운영 판정과 사용자 화면

2026-12-02 사용자 추가 지침을 적용했다. 기존 업무/원본/활동/예산을 보존하고, 현재 저장된 유효 자료를 이번 분석 범위로 확정한다. 추가 자료를 기다리지 않는다. UI는 일반 사용자가 부서·업무 선택과 실행 버튼으로 사용할 수 있게 변경했다.

## 현재 판정의 의미

모든 업무에 0–100 보수적 점수, 전체 O/X, 일부 활동 O/X, 판정 이유, 실제 실행 가능한 결과물, 사람 유지 범위와 최종 수행 방식을 저장한다. 기존 사전 평가의 INSUFFICIENT_DATA를 최종 운영 판단으로 사용하지 않는다. 과거 결과는 삭제하지 않는다.

전체 O와 보조 활동 O를 구분한다. 현재 도구는 정리·점검·원문 편집이며, 업무 목적 달성·현장 수행·승인·책임 전체를 실행하는 도구가 아니다. 따라서 업무 전체의 수행 입증 여부와 보조 적용 여부는 서로 다를 수 있다. X는 현재 MVP의 적용 제외 판단이며 영구적인 기술 불가능 판정이 아니다.

8개 평가 항목과 가중치 15/10/15/10/15/15/10/10, 0–5 항목 점수, 70점 적용 기준은 **사용자 지침에 따른 본 프로젝트 정책**이다. 외부 기관의 공식 점수나 통계적 성공 확률이 아니다. 경제성 등 입증되지 않은 항목은 중간값을 넣지 않고 하한 0·상한 5로 관리하며, 운영 O/X는 하한과 필수 조건으로 결정한다. 자료/도구/수행 목적을 함께 검토하며, 활동의 직접 인용이 없는 경우 다른 필드의 인용만으로 O를 부여하지 않는다.

## 조사한 1차 자료와 적용

각 자료는 2026-12-02에 웹 본문을 확인했다. 전체 문서나 데이터 세트는 다운로드하지 않았다. 외부 기업의 시간·단가·생산성 비율은 현재 회사의 수치로 사용하지 않았다.

| 자료 | URL | 적용한 방법 |
|---|---|---|
| UiPath Detailed Assessment Algorithm | https://docs.uipath.com/automation-hub/automation-suite/2.2510/user-guide/information-about-the-detailed-assessment-algorithm | 실현 가능성의 이진 판정, 입력 구조·디지털화·변동성 및 경제성 구분 |
| UiPath Agentic AI Assessment | https://docs.uipath.com/automation-hub/automation-cloud/latest/user-guide/agentic-ai-assessment | 수행 목표·입력·출력·현재 도구와 사람 개입 조건 |
| NIST AI RMF | https://www.nist.gov/itl/ai-risk-management-framework | 위험 통제·평가·추적 가능성. 과거 PARTIAL 근거의 불확실성은 원본에서 보존 |
| Anthropic Building Effective Agents | https://www.anthropic.com/research/building-effective-agents | 단순하고 조합 가능한 워크플로·기존 도구 재사용. 신규 프레임워크 없음 |
| Microsoft Case Overview Statistics | https://learn.microsoft.com/en-us/power-automate/minit/case-overview-statistics | 사례/이벤트/기간/실제 작업시간의 구분. 두 시각이나 일정 길이를 노동시간으로 바꾸지 않음 |
| APQC Process Frameworks | https://www.apqc.org/process-frameworks | 업무·활동·동일 처리 범위를 구분하여 결과 집계 |
| METR Time Horizons | https://metr.org/time-horizons/ | 인간 전문가 완료시간과 모델 성공 범위를 구분. 소프트웨어 과제 성과를 회사 전체 업무로 전이하지 않음 |
| MIT FutureTech Beyond AI Exposure | https://futuretech.mit.edu/publication/beyond-ai-exposure-which-tasks-are-cost-effective-to-automate-with-computer-vision | 기술적 수행 가능성과 경제적 도입 타당성을 분리. 논문의 절감/적용 비율을 전용하지 않음 |
| OpenAI GDPval | https://openai.com/index/gdpval/ | 실제 참고 자료와 업무 결과물을 연결하여 평가하는 방법만 참조 |

## 실제 실행과 검증

기존 읽기 전용 워크플로, SQLite, 원문 위치, 해시와 잠금을 재사용한다. 현재 저장 자료 범위를 명시한 `stored_company` 접근은 로컬 도구에만 허용하며 외부 LLM 전송에는 사용하지 않는다. 자료는 40개 이하/크기 제한 배치로 처리한다. 회사 원문을 STEP별로 다시 복사하지 않는다.

자료 목록, 회계 시트 검사, 일정 집계 외에 기록 기반 회고/인수인계/안내 초안과 저장 코드 정책 점검을 연결했다. 새 LLM 생성이나 실제 외부 게시·지급·키 교체·코드 병합을 수행했다고 표시하지 않는다. 안내문은 저장된 문구의 인용·편집 초안이다. 교육/행사 기록의 지시나 계획을 완료 실적으로 바꾸지 않는다.

실행 결과는 별도로 원문 인용 위치, 자료 목록, 회계 열 합계의 재계산, 일정 식별자 집합과 파일 수 등을 확인한다. ‘규칙 검사 통과’를 전체 업무 정확도 100%나 독립적인 인간 평가로 표시하지 않는다. 실패는 보존하며 O 대상의 결과 연결 누락을 별도 검사한다.

## 비교와 최종 보고서

인간 측 수행 구조는 기존 절차·역할·자료 수·행/셀 수·문서 분량·활동 수에서 도출한다. 동일 입력 범위를 처리해야 하는 기존 방식의 작업량과 실제 프로그램 처리량을 비교하며, 인간이 실험에서 실제로 수행했다고 주장하지 않는다. 일정 길이·마감 간격은 노동시간이 아니다.

현재 자료에서 동일 작업량의 노동시간·단가·연간 빈도를 입증하지 못하는 지표는 계산에서 제외하고 그 이유와 포함 범위를 적는다. 가상 수치나 다른 기업 평균으로 대체하지 않는다. 최종 업무 수행 방식은 비워두지 않으며, 검사에 통과한 보조 결과를 활용하는 일부 활동 자동화 또는 기존 사람 수행 유지로 확정한다.

기업 보고서는 하나의 현재 결과로 생성한다. 이전 시나리오 엔진은 호환성을 위해 보존하되 기본 사용자 화면에서는 낙관·기준·보수적 가정 입력을 제거했다. 보고서는 모든 업무, 판정, 실행 기록, 산출물과 사람 유지 범위를 연결한다. 문서/표 다운로드는 HTML·Excel 호환 CSV로 제공한다.
