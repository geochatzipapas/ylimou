@echo off
cd /d %~dp0
where python >nul 2>nul || (echo [!] Den vrethike Python. Egkatastise to apo https://www.python.org/downloads/ ^(tsekare "Add python.exe to PATH"^) & pause & exit /b 1)
if not exist .venv (
  echo Proti ekkinisi: dimiourgia periballontos...
  python -m venv .venv
)
echo Elegxos vivliothikon...
.venv\Scripts\python -m pip install -q -r requirements.txt
set YLIMOU_HOST=0.0.0.0
start "" http://127.0.0.1:5000
.venv\Scripts\python app.py
pause
