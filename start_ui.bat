@echo off
chcp 65001 >nul
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo [ERROR] .venv not found. Run these first:
    echo   python -m venv .venv
    echo   .venv\Scripts\pip install -r requirements.txt
    pause
    exit /b 1
)

echo Starting StudySystem ...
echo   Web : http://127.0.0.1:8600/
echo   API : http://127.0.0.1:8600/docs
echo.
start "" cmd /c "timeout /t 3 >nul & start http://127.0.0.1:8600/"
".venv\Scripts\python.exe" run_ui.py %*
pause
