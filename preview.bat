@echo off
setlocal
cd /d "%~dp0"
call start_temp.bat
exit /b %errorlevel%
