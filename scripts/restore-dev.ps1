$ErrorActionPreference='Stop'; $Root=Split-Path -Parent $PSScriptRoot; Set-Location $Root
if(!(Get-Command python -ErrorAction SilentlyContinue)){throw 'System Python 3.12.10 is required. The restore tool does not depend on .venv.'}
if(Test-Path .venv){
  try { & .venv\Scripts\python.exe -V | Out-Null; & .venv\Scripts\python.exe -m pip check | Out-Null; if($LASTEXITCODE -eq 0){Write-Output 'Existing .venv is healthy'; exit 0} } catch {}
  $backup='.venv-broken-'+(Get-Date -Format 'yyyyMMdd-HHmmss'); Rename-Item .venv $backup
}
python -m venv .venv
& .venv\Scripts\python.exe -m pip install -r backend/requirements.txt
& .venv\Scripts\python.exe -m pip install -r backend/requirements-test.txt
if(Test-Path backend/requirements-browser.txt){& .venv\Scripts\python.exe -m pip install -r backend/requirements-browser.txt}
if(Test-Path frontend/package-lock.json){npm.cmd ci --prefix frontend}
& .venv\Scripts\python.exe -V
& .venv\Scripts\python.exe -m pip check
