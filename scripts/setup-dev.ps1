$ErrorActionPreference='Stop'; $Root=Split-Path -Parent $PSScriptRoot; Set-Location $Root
if(!(Get-Command python -ErrorAction SilentlyContinue)){throw 'Python 3.12 is required'}
if(!(Test-Path .venv\Scripts\python.exe)){python -m venv .venv}
$Py=(Resolve-Path .venv\Scripts\python.exe).Path
& $Py -m pip install -r backend/requirements.txt
& $Py -m pip install -r backend/requirements-test.txt
if(Test-Path backend/requirements-browser.txt){& $Py -m pip install -r backend/requirements-browser.txt}
if(Test-Path frontend/package-lock.json){npm.cmd ci --prefix frontend}
& $Py -m unittest discover -s tests -p test_api.py
& $Py -m pip check
