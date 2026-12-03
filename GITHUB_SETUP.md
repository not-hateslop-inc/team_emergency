# GitHub 버전 설치·데이터 안내

저장소: https://github.com/not-hateslop-inc/team_emergency

## 무엇이 포함되나요?

Python·Streamlit 코드, 기본 설정, 프롬프트, 단위 테스트, 로컬 브라우저 검증 도구와 문서를 포함합니다. 기존 팀의 기획서·이미지와 Git 이력을 유지합니다.

`.env`, API 키·인증 파일, `data/`, `outputs/`, 로그와 가상환경은 제외합니다. 따라서 GitHub에 올려도 현재 PC의 수집 결과와 실측 기록은 업로드되지 않으며, 로컬에는 그대로 남습니다. 빈 복제본에서 기존 교육 상세가 곧바로 나타나지는 않습니다.

## Windows에서 설치

현재 교육 MVP는 Python 3.13에서 테스트했습니다. 기존 베이스의 Python 3.14 검증 기록과 구분합니다.

```powershell
git clone https://github.com/not-hateslop-inc/team_emergency.git
cd team_emergency
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m streamlit run frontend/app.py --server.port 8502
```

`.env`가 이미 있으면 예시로 덮어쓰지 마세요. 자신의 키는 로컬 `.env`에만 입력합니다. 새 예시는 외부 LLM 처리를 비활성화합니다. 실제 모델을 쓸 때만 동의·예산을 확인하고 `ALLOW_EXTERNAL_LLM_PROCESSING=true`로 변경하세요. 단위 테스트에는 실제 API 키나 원본 DB가 필요하지 않습니다. `requirements.lock.txt`는 기존 베이스 환경 기록이며, 교육 MVP의 현재 검증 환경 전체를 다시 잠근 파일은 아닙니다.

## 기존 결과를 이어서 보려면

현재 `C:\hong_chul`에서 계속 실행하면 기존 데이터가 유지됩니다. 다른 PC에서 동일 결과를 보려면 팀이 허용한 별도 전달 경로로 `data/`와 해당 `outputs/`를 전달해야 합니다. DB를 복사할 때는 앱과 수집·분석 프로세스를 종료하세요. `.env`와 인증 파일은 공유하지 않습니다. 재수집이나 유료 분석은 설치 절차가 아니며 자동으로 수행하지 않습니다.

자료가 복원되면 **업무 핸드북 → 업무 선택**에서 정의를 읽고 **이 업무 검토하기** 버튼으로 이동합니다. **업무별 진행**에서 사람 수행 예시 → 평가·검토 → 시험 → 비교·보고서를 순서대로 진행하며 화면을 여는 것만으로는 실행하지 않습니다. 수집은 사이드바 자료 관리에 있습니다. 교육 공지의 개별 시험·모델 초안·로컬 게시판·실제 비교 실험·예외 검증은 **사이드바 → 개별 활동 실험 → 교육 공지 실험실 열기**에서 사용합니다. 세부 범위와 미측정 항목은 [EDUCATION_MVP.md](EDUCATION_MVP.md)를 확인하세요.

`tools/validate_education*_ui.py`는 기존 저장 Run과 Microsoft Edge를 사용하는 로컬 통합 검증 도구입니다. 빈 복제본에서 실행하는 단위 테스트와 구분합니다. 합성 비교 예시는 실제 회사 실적으로 사용하지 않습니다.

## 팀 작업 방법

현재 후속 기능은 기존 `main` 이력 위의 `codex/faster-task-rerun` 작업 브랜치에서 PR #2로 검토합니다. 교육 MVP의 이전 PR #1과 구분합니다. 원격 main을 강제로 덮어쓰지 않습니다. 병합 전에는 GitHub의 해당 브랜치를 선택해 확인하거나 다음처럼 내려받습니다.

```powershell
git fetch origin
git switch --track origin/codex/faster-task-rerun
```

팀 저장소에 쓰기 권한이 있으면 포크 없이 작업 브랜치를 push할 수 있습니다. 쓰기 권한이 없다면 팀의 권한 부여 또는 포크 절차가 필요합니다. 후속 작업은 각자 브랜치에서 커밋하고 main 대상 PR로 검토합니다.

새 커밋 전에는 `git status --short`, `git diff --cached --stat`, `git check-ignore .env`로 업로드 범위를 확인하세요. 출처별 자료 이용 조건을 확인하지 않았으므로 이 저장소에 임의의 오픈소스 라이선스를 추가하지 않았습니다.
