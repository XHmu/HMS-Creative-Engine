param(
  [ValidateSet('status','fetch','push','verify','doctor')][string]$Action='status',
  [string]$Branch=''
)
$ErrorActionPreference='Stop'
$Repo=(Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$Proxy='http://127.0.0.1:12450'
Set-Location $Repo

function Invoke-Git([string[]]$Args) { & git.exe @Args; if($LASTEXITCODE -ne 0){ throw "git failed: $($Args -join ' ')" } }
function CurrentBranch { return ((git branch --show-current).Trim()) }
function CleanWorkspace { return [string]::IsNullOrWhiteSpace((git status --porcelain)) }
function RequireSafePush {
  if(-not (CleanWorkspace)){ Write-Host 'STOP: 工作区存在未提交改动。'; git status --short; exit 2 }
  $b=CurrentBranch
  if([string]::IsNullOrWhiteSpace($b) -or $b -eq 'main'){ Write-Host 'STOP: 禁止推送 main 或未命名分支。'; exit 2 }
  $remote=''
  try { $remote=(git rev-parse --abbrev-ref --symbolic-full-name "${b}@{upstream}" 2>$null) } catch {}
  if($LASTEXITCODE -eq 0 -and $remote){ $counts=(git rev-list --left-right --count "$remote...$b").Trim().Split(); if([int]$counts[0] -gt 0){Write-Host 'STOP: 本地与远端已分叉，请人工处理。'; exit 3} }
  $forbidden='(^|/)(data|HMS-Temp-Data|Raw|\.aws)(/|$)|(^|/)(hms\.db|.*\.sqlite)$'
  $bad=@()
  try { $bad=@(git diff --name-only "origin/$b..$b" 2>$null | Where-Object {$_ -match $forbidden}) } catch {}
  if($bad.Count -eq 0){ try { $bad=@(git ls-files | Where-Object {$_ -match $forbidden}) } catch {} }
  if($bad){Write-Host 'STOP: 待推送提交包含禁止路径：';$bad;exit 4}
}

switch($Action){
 'status' { Write-Host "repo=$Repo"; Write-Host "branch=$(CurrentBranch)"; git status --short --branch; git log -1 --oneline; $b=CurrentBranch; $up=git rev-parse --verify --quiet "origin/$b" 2>$null; if($LASTEXITCODE -eq 0 -and $up){ git rev-list --left-right --count "origin/$b...$b" 2>$null } else { Write-Host "upstream=(none)" }; exit 0 }
 'doctor' { Write-Host "proxy=$Proxy"; git config --get http.proxy; $p=Get-NetTCPConnection -LocalPort 12450 -State Listen -ErrorAction SilentlyContinue; if($p){'proxy_port=LISTENING'}else{'proxy_port=NOT_LISTENING'}; try{Invoke-WebRequest 'https://github.com' -Proxy $Proxy -Method Head -TimeoutSec 10 | Select-Object -ExpandProperty StatusCode}catch{Write-Host "github=FAILED: $($_.Exception.Message)";exit 1} }
 'fetch' { git -c http.proxy=$Proxy fetch origin }
 'push' { RequireSafePush; $b=if($Branch){$Branch}else{CurrentBranch}; if($b -eq 'main'){throw 'main push forbidden'}; git -c http.proxy=$Proxy push origin $b }
 'verify' { $b=if($Branch){$Branch}else{CurrentBranch}; $local=(git rev-parse $b).Trim(); $remote=(git ls-remote --heads origin $b | ForEach-Object {($_ -split '\s+')[0]}).Trim(); Write-Host "branch=$b"; Write-Host "local=$local"; Write-Host "remote=$remote"; if($local -ne $remote){exit 1} }
}
