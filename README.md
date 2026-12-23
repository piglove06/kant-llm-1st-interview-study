# KANT 모의면접 채점기 (로컬 Streamlit 앱)

3:1 모의면접 음성 파일(`.mp3`, `.m4a`, `.wav`)을 Gemini API로 직접 분석해 정확성·전달력을 채점하고, SQLite에 저장하며, 인원별 HTML 보고서 및 전원 ZIP 파일을 생성하는 로컬 웹앱입니다.

## 파일 구조

```text
kant-interview-grader/
├── app.py               # Streamlit 웹 화면 (설정, 평가지표, 면접 채점, 결과)
├── grader.py            # Gemini API 음성 업로드, structured output 분석, 점수 계산
├── db.py                # SQLite 데이터베이스 초기화 및 인원/주차/채점/1등 저장
├── report.py            # 인원별 HTML 보고서 및 전원 ZIP 파일 생성
├── git_sync.py          # config.toml 기반 Git 저장소 자동 복사·commit·push
├── config.toml          # Git 자동 저장 등 일반 설정 파일 (비밀정보 없음)
├── requirements.txt     # 필요한 파이썬 패키지 목록
├── .env.example         # 환경변수 설정 예시 (.env로 복사해 사용)
├── .env                 # 실제 API 키와 모델명 (git에 올라가지 않음)
├── .gitignore           # .env, outputs/, *.db 등 제외 설정
├── _start.bat          # Windows 원클릭 실행 배치 파일
├── interview_grader.db  # 자동 생성되는 SQLite DB 파일
└── results/             # 자동 생성되는 HTML 결과 폴더 (주차/이름별, GitHub에 올라감)
```

## 설치 및 실행 방법 (Windows)

### 방법 1: 배치 파일로 실행 (가장 쉬움)
`_start.bat`를 더블클릭하면 가상환경 생성, 패키지 설치, 앱 실행을 자동으로 진행합니다. [uv](https://docs.astral.sh/uv/)가 설치되어 있어야 합니다.

### 방법 2: 터미널(PowerShell)에서 직접 실행
```powershell
# 1. 가상환경 활성화
.venv\Scripts\Activate.ps1

# 2. 패키지 설치 (최초 1회)
uv pip install -r requirements.txt

# 3. .env 설정 (.env 파일에 아래 형식으로 입력)
# GEMINI_API_KEY=본인_API_키
# GEMINI_API_KEY_2=두번째_키 (선택, 채점할 때마다 다음 키를 차례로 사용)
# GEMINI_MODEL=gemini-4-hydrogen

# 4. 웹앱 실행
uv run streamlit run app.py
```

## 주요 함수 설명

- **`grader.py`**
  - `evaluate_audio_interview(...)`: 음성 파일을 Gemini File API로 업로드(`client.files.upload`)하고, 처리 완료를 기다린 뒤 `temperature=0`과 Pydantic `AudioEvaluationPayload` 스키마(structured output)로 채점 결과를 받습니다.
  - `compute_scores(...)`: AI가 반환한 항목별 점수만 받아 정확성 평균(10점), 전달력 환산(해당 없음 제외 후 10점 환산), Total(20점 만점)을 Python 코드로 계산합니다.
- **`db.py`**
  - `init_db()`: `members`, `weeks`, `evaluations`, `winners` 테이블을 생성하고 기본 인원(이정원, 이정로, 천희재, 이정수)과 1주차를 넣습니다.
  - `save_evaluation(...)` / `latest_evaluations_by_candidate(...)`: 채점 결과를 저장하고, 주차별·면접생별 가장 최근 결과를 조회합니다.
  - `save_winner(...)` / `list_winners()`: 주차별 1등(동점 시 정확성 우선, 모두 같으면 공동 1등)을 저장하고 조회합니다.
- **`report.py`**
  - `save_candidate_html(...)`: 면접생 1명의 정확성(질문별 장점/단점/기타), 전달력(항목별 점수·근거 시각·이유), 억양·말투 코멘트가 담긴 HTML 파일을 `results/N주차/이름/`에 저장합니다. 같은 이름이 있으면 뒤 숫자를 1씩 올리고, 면접관 의견에는 평균과 면접관별 점수·코멘트를 표시합니다.
  - `build_week_zip(...)`: 이번 주 인원별 HTML 파일들을 하나의 ZIP으로 묶어 다운로드용으로 만듭니다(폴더에 저장하지 않음).
- **`git_sync.py`**
  - `sync_html_to_git(...)`: `config.toml`의 `[git]` 설정이 켜져 있으면 `{repo_path}/{results_dir}/{n}주차/{면접생이름}/` 폴더에 저장된 HTML을, `auto_push = true`일 때 `git add` → `commit` → `push`까지 실행합니다.

## 여러 명 채점

`4. 다대1 면접 및 AI 채점` 탭에서 면접생별로 음성파일을 1개씩 올리고 `[AI 채점]`을 누르면 한 명씩 차례로 채점합니다. 한 명이 실패해도 나머지는 계속하며, 다시 누르면 실패한 사람만 채점합니다. 채점 중에는 다른 버튼을 누르거나 새로고침하지 마세요.

## Git 자동 저장 설정 방법 (`config.toml`)

코드와 결과 파일을 같은 Private 레포지토리에서 함께 관리할 수 있습니다.
1. GitHub에 **Private** 레포지토리(예: `kant-llm-1st-interview-study`)를 생성합니다.
2. 현재 폴더를 Git 저장소로 연결하고, `.env` / `*.db` / `.venv/`가 `.gitignore`로 제외되는지 확인한 뒤 최초 1회 push 합니다.
3. [config.toml](config.toml)에서 `enabled = true`로 바꾸면 됩니다.
   ```toml
   [git]
   enabled = true
   repo_path = "."
   results_dir = "results"
   branch = "main"
   week_folder_format = "{week}주차"
   auto_push = true
   ```
   저장하면 `[AI 채점]` 완료 시 자동으로 `results/1주차/이정수/KANT_1주차_이정수_1.html` 형태로 저장·업로드됩니다.
