@echo off
setlocal
cd /d "%~dp0"
set /p HMS_WINDOW_VERSION=<VERSION
title HMS Creative Engine %HMS_WINDOW_VERSION%
set "HMS_ENVIRONMENT=formal"
if not exist ".venv\Scripts\python.exe" (
  py -3.12 -m venv .venv || python -m venv .venv
  if errorlevel 1 goto fail
)
".venv\Scripts\python.exe" -c "import sys; assert sys.version_info[:2] == (3,12)"
if errorlevel 1 goto fail
".venv\Scripts\python.exe" -c "import fastapi,uvicorn,pydantic; assert (fastapi.__version__,uvicorn.__version__,pydantic.__version__)==('0.141.1','0.52.1','2.13.4')" >nul 2>&1
if errorlevel 1 (
  echo Installing backend dependencies...
  ".venv\Scripts\python.exe" -m pip install -r backend\requirements.txt
  if errorlevel 1 goto fail
)
if not exist "frontend\dist\index.html" (
  echo Frontend build missing. Run npm.cmd ci and npm.cmd run build in frontend.
  goto fail
)
".venv\Scripts\python.exe" launcher.py
if errorlevel 1 goto fail
exit /b 0
:fail
echo Startup failed. Check messages above. Your data files have not been intentionally removed.
pause
exit /b 1
