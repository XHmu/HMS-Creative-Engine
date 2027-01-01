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

# 禁止随提交外泄的路径：正式数据 / 临时数据 / 原始素材 / 凭据 / 数据库
$script:ForbiddenPath='(^|/)(data|HMS-Temp-Data|Raw|recovery-backups|\.aws)(/|$)|(^|/)(hms\.db|.*\.sqlite)$'

function PushBase([string]$Target){
  # 返回用于计算"待推送提交"的基线引用；无法判定时 fail-closed（已 exit）。
  $upstream=$null
  try { $upstream=(git rev-parse --abbrev-ref --symbolic-full-name "${Target}@{upstream}" 2>$null).Trim() } catch {}
  if($LASTEXITCODE -eq 0 -and $upstream){
    $counts=(git rev-list --left-right --count "$upstream...$Target" 2>$null).Trim().Split()
    if($counts.Count -ge 1 -and [int]$counts[0] -gt 0){ Write-Host 'STOP: 本地与远端已分叉，请人工处理。'; exit 3 }
    return $upstream
  }
  # 无上游（如新分支）：以与 origin 默认分支的 merge-base 为待推送基线。
  $def='main'
  try {
    $head=(git symbolic-ref --short refs/remotes/origin/HEAD 2>$null).Trim()
    if($head -match '^origin/(.+)$'){ $def=$Matches[1] }
  } catch {}
  if(-not (git rev-parse --verify --quiet "origin/$def" 2>$null)){ Write-Host "STOP: 无上游且找不到 origin/$def，无法判定待推送提交基线。"; exit 5 }
  $mb=(git merge-base "origin/$def" $Target 2>$null).Trim()
  if($LASTEXITCODE -ne 0 -or -not $mb){ Write-Host "STOP: 与 origin/$def 无共同祖先，无法判定待推送提交基线。"; exit 5 }
  return $mb
}

function RequireSafePush([string]$Target){
  if([string]::IsNullOrWhiteSpace($Target)){ Write-Host 'STOP: 未指定待推送分支。'; exit 5 }
  if(-not (CleanWorkspace)){ Write-Host 'STOP: 工作区存在未提交改动。'; git status --short; exit 2 }
  if($Target -eq 'main'){ Write-Host 'STOP: 禁止推送 main。'; exit 2 }
  $targetSha=$null
  try { $targetSha=(git rev-parse --verify --quiet $Target 2>$null).Trim() } catch {}
  if(-not $targetSha){ Write-Host "STOP: 无法解析待推送分支 $Target 的提交对象。"; exit 5 }
  $base=PushBase $Target
  # 扫描 base..Target 全历史改动路径（含先提交后删除），仅看最终差异会漏掉已删除的敏感文件。
  $bad=@()
  $logExit=0
  try {
    $paths=git log --name-only --pretty=format: "$base..$Target" 2>$null
    $logExit=$LASTEXITCODE
    $bad=@($paths | Where-Object { $_ -and ($_.Trim() -match $script:ForbiddenPath) } | Sort-Object -Unique)
  } catch { $logExit=1 }
  if($logExit -ne 0){ Write-Host 'STOP: 无法扫描待推送提交历史，fail-closed 拒绝推送。'; exit 5 }
  if($bad.Count -gt 0){ Write-Host 'STOP: 待推送提交历史包含禁止路径：'; $bad; exit 4 }
}

switch($Action){
 'status' { Write-Host "repo=$Repo"; Write-Host "branch=$(CurrentBranch)"; git status --short --branch; git log -1 --oneline; $b=CurrentBranch; $up=git rev-parse --verify --quiet "origin/$b" 2>$null; if($LASTEXITCODE -eq 0 -and $up){ git rev-list --left-right --count "origin/$b...$b" 2>$null } else { Write-Host "upstream=(none)" }; exit 0 }
 'doctor' { Write-Host "proxy=$Proxy"; git config --get http.proxy; $p=Get-NetTCPConnection -LocalPort 12450 -State Listen -ErrorAction SilentlyContinue; if($p){'proxy_port=LISTENING'}else{'proxy_port=NOT_LISTENING'}; try{Invoke-WebRequest 'https://github.com' -Proxy $Proxy -Method Head -TimeoutSec 10 | Select-Object -ExpandProperty StatusCode}catch{Write-Host "github=FAILED: $($_.Exception.Message)";exit 1} }
 'fetch' { git -c http.proxy=$Proxy fetch origin }
 'push' {
   $b=CurrentBranch
   if([string]::IsNullOrWhiteSpace($b)){ Write-Host 'STOP: 处于未命名（分离 HEAD）分支，仅允许推送当前分支。'; exit 2 }
   if($Branch -and $Branch -ne $b){ Write-Host "STOP: 仅允许推送当前分支（当前=$b，请求=$Branch）。"; exit 5 }
   RequireSafePush $b
   git -c http.proxy=$Proxy push origin $b
 }
 'verify' { $b=if($Branch){$Branch}else{CurrentBranch}; $local=(git rev-parse $b).Trim(); $remote=(git ls-remote --heads origin $b | ForEach-Object {($_ -split '\s+')[0]}).Trim(); Write-Host "branch=$b"; Write-Host "local=$local"; Write-Host "remote=$remote"; if($local -ne $remote){exit 1} }
}
