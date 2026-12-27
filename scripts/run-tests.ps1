param([string]$Pattern='')
$ErrorActionPreference='Stop'; $Root=Split-Path -Parent $PSScriptRoot; Set-Location $Root
if(!(Test-Path .venv\Scripts\python.exe)){throw 'Run scripts/setup-dev.ps1 or restore-dev.ps1 first'}
$playwrightCache='C:\Users\XHmu\AppData\Local\ms-playwright'
$chromium=Join-Path $playwrightCache 'chromium-1260\chrome-win64\chrome.exe'
if(Test-Path $chromium){
  $env:PLAYWRIGHT_BROWSERS_PATH=$playwrightCache
  $env:CHROMIUM_PATH=$chromium
}else{Write-Warning "Stable Playwright Chromium not found at $chromium"}
$env:HMS_DATA_DIR=Join-Path ([IO.Path]::GetTempPath()) ('hms-test-'+[guid]::NewGuid())
New-Item -ItemType Directory $env:HMS_DATA_DIR | Out-Null
try { if($Pattern){& .venv\Scripts\python.exe -B -m unittest discover -s tests -p $Pattern}else{& .venv\Scripts\python.exe -B -m unittest discover -s tests}; if($LASTEXITCODE){exit $LASTEXITCODE} } finally {Remove-Item -LiteralPath $env:HMS_DATA_DIR -Recurse -Force -ErrorAction SilentlyContinue}
