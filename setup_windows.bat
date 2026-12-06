@echo off
chcp 65001 > nul
REM === IB Daily News Run - Windows 최초 설치 ===
cd /d %~dp0
python -m venv .venv || goto :err
call .venv\Scripts\activate.bat
python -m pip install --upgrade pip
pip install -r requirements.txt || goto :err
python -m playwright install chromium
if not exist .env copy .env.example .env
echo.
echo [완료] run_windows.bat 을 실행하세요.
pause
exit /b 0
:err
echo [오류] 설치 중 문제가 발생했습니다. Python 3.10 이상이 설치되어 있는지 확인하세요.
pause
exit /b 1
