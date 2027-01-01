@echo off
setlocal
cd /d "%~dp0"
title HMS Creative Engine 0.7.0 临时环境
set "HMS_ENVIRONMENT=temp"
if not exist ".venv\Scripts\python.exe" (
  py -3.12 -m venv .venv || python -m venv .venv
  if errorlevel 1 goto fail
)
for /f "usebackq delims=" %%D in (`".venv\Scripts\python.exe" launcher.py --dev-data-dir`) do set "HMS_DATA_DIR=%%D"
if not defined HMS_DATA_DIR goto fail
if not exist "%HMS_DATA_DIR%" mkdir "%HMS_DATA_DIR%"
if not exist "%HMS_DATA_DIR%\hms.db" (
  echo Preparing full-book Schema 9 library...
  ".venv\Scripts\python.exe" tools\prepare_fullbook_temp.py --output "%HMS_DATA_DIR%\hms.db"
  if errorlevel 1 goto fail
)
".venv\Scripts\python.exe" -c "import sys; assert sys.version_info[:2] == (3,12)"
if errorlevel 1 goto fail
if not exist "frontend\dist\index.html" (
  echo Frontend build missing. Run npm.cmd --prefix frontend run build.
  goto fail
)
".venv\Scripts\python.exe" launcher.py
if errorlevel 1 goto fail
exit /b 0
:fail
echo Temporary HMS startup failed. No formal data directory was selected.
pause
exit /b 1
