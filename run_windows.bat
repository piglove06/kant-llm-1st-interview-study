@echo off
chcp 65001 >nul
cd /d %~dp0

if not exist .venv (
    echo [1/3] 가상환경 생성 중...
    python -m venv .venv
)

call .venv\Scripts\activate.bat

echo [2/3] 패키지 확인/설치 중...
pip install -r requirements.txt

if not exist .env (
    copy .env.example .env >nul
    echo.
    echo [안내] .env 파일이 생성되었습니다. 메모장으로 열어 GEMINI_API_KEY를 입력한 뒤 다시 실행하세요.
    notepad .env
    pause
    exit /b
)

echo [3/3] KANT 모의면접 채점기 실행 중...
streamlit run app.py
pause
