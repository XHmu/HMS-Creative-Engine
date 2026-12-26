@echo off
setlocal
cd /d "%~dp0"
set "HMS_DATA_DIR=%~dp0acceptance-data"
set "PREVIEW_PY=..\HMS-Creative-Engine-0.2.1\HMS-Creative-Engine-0.2.1\.venv\Scripts\python.exe"
if not exist ".venv\Scripts\python.exe" if exist "%PREVIEW_PY%" (
  "%PREVIEW_PY%" launcher.py
  if errorlevel 1 pause
  exit /b
)
call start.bat
