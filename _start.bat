@echo off
setlocal
cd /d "%~dp0"

where uv >nul 2>nul
if errorlevel 1 (
    echo [ERROR] uv is not installed. See https://docs.astral.sh/uv/
    pause
    exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
    echo [1/3] Creating virtual environment...
    uv venv
    if errorlevel 1 goto failed
)

echo [2/3] Checking packages...
uv pip install -r requirements.txt
if errorlevel 1 goto failed

if not exist ".env" (
    copy ".env.example" ".env" >nul
    echo [INFO] .env was created. Enter your GEMINI_API_KEY, save it, then run this file again.
    notepad ".env"
    pause
    exit /b 0
)

echo [3/3] Starting KANT interview grader...
uv run streamlit run app.py
pause
exit /b 0

:failed
echo [ERROR] Setup failed. Check the message above.
pause
exit /b 1
