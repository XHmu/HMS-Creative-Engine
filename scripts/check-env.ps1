param([switch]$Quiet,[string]$ExpectedBaseline='')
$ErrorActionPreference='Continue'; $Root=Split-Path -Parent $PSScriptRoot; Set-Location $Root
function Check($Name,[scriptblock]$Action){try{$value=& $Action;if($value){Write-Output "PASS  $Name  $value"}else{Write-Output "WARNING  $Name"}}catch{Write-Output "FAIL  $Name  $($_.Exception.Message)"}}
Check 'Python system' {python -V 2>&1}
Check 'Project venv' {if(Test-Path .venv\Scripts\python.exe){& .venv\Scripts\python.exe -V 2>&1}else{throw 'missing .venv'} }
Check 'FastAPI' {& .venv\Scripts\python.exe -c 'import fastapi;print(fastapi.__version__)'}
Check 'Uvicorn' {& .venv\Scripts\python.exe -c 'import uvicorn;print(uvicorn.__version__)'}
Check 'Pydantic' {& .venv\Scripts\python.exe -c 'import pydantic;print(pydantic.__version__)'}
Check 'Playwright Python' {& .venv\Scripts\python.exe -c 'import playwright;print(playwright.__file__)'}
Check 'Playwright Chromium cache' {
  $cache='C:\Users\XHmu\AppData\Local\ms-playwright'
  $browser=Join-Path $cache 'chromium-1260\chrome-win64\chrome.exe'
  if(Test-Path $browser){"$browser"}else{throw "missing Chromium at $browser"}
}
Check 'Node' {node -v}
Check 'npm' {npm -v}
Check 'Frontend dependencies' {if(Test-Path frontend\node_modules){'present'}else{throw 'missing frontend/node_modules'}}
Check 'Git status' {git status --short --branch}

Write-Output '--- HMS version / baseline ---'
$baselineArgs=@('tools\baseline_check.py')
if($ExpectedBaseline){$baselineArgs+=@('--expected',$ExpectedBaseline)}
if(Test-Path .venv\Scripts\python.exe){
  & .venv\Scripts\python.exe @baselineArgs
}else{
  python @baselineArgs
}
if($LASTEXITCODE -ne 0){exit $LASTEXITCODE}
