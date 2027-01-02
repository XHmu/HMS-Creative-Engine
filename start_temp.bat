@echo off
setlocal
cd /d "%~dp0"
set /p HMS_WINDOW_VERSION=<VERSION
title HMS Creative Engine %HMS_WINDOW_VERSION% 临时环境
set "HMS_ENVIRONMENT=temp"
if not exist ".venv\Scripts\python.exe" (
  py -3.12 -m venv .venv || python -m venv .venv
  if errorlevel 1 goto fail
)
for /f "usebackq delims=" %%D in (`".venv\Scripts\python.exe" launcher.py --dev-data-dir`) do set "HMS_DATA_DIR=%%D"
if not defined HMS_DATA_DIR goto fail
if not exist "%HMS_DATA_DIR%" mkdir "%HMS_DATA_DIR%"
".venv\Scripts\python.exe" -c "import sys; assert sys.version_info[:2] == (3,12)"
if errorlevel 1 goto fail
".venv\Scripts\python.exe" -c "import fastapi,uvicorn,pydantic; assert (fastapi.__version__,uvicorn.__version__,pydantic.__version__)==('0.141.1','0.52.1','2.13.4')" >nul 2>&1
if errorlevel 1 (
  echo Installing backend dependencies...
  ".venv\Scripts\python.exe" -m pip install -r backend\requirements.txt
  if errorlevel 1 goto fail
)
echo Checking temporary full-book Schema 9 library...
".venv\Scripts\python.exe" tools\prepare_fullbook_temp.py --output "%HMS_DATA_DIR%\hms.db"
if errorlevel 1 goto fail
echo Preparing temporary business projection...
".venv\Scripts\python.exe" tools\prepare_temp_business.py --db "%HMS_DATA_DIR%\hms.db"
if errorlevel 1 goto fail
if not exist "frontend\dist\index.html" (
  echo Frontend build missing. Run npm.cmd --prefix frontend run build.
  goto fail
)
".venv\Scripts\python.exe" launcher.py
if errorlevel 1 goto fail
exit /b 0
:fail
echo Temporary HMS startup failed or the existing database was preserved unchanged. No formal data directory was selected.
pause
exit /b 1
