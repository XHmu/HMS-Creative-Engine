$ErrorActionPreference='Continue'
Write-Output '=== Windows proxy'; Get-ItemProperty 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Internet Settings' | Select-Object ProxyEnable,ProxyServer,AutoConfigURL
Write-Output '=== Environment proxy'; Get-ChildItem Env: | Where-Object Name -Match 'proxy' | Select-Object Name,Value
Write-Output '=== Local proxy'; Test-NetConnection 127.0.0.1 -Port 12450 -InformationLevel Detailed
Write-Output '=== GitHub'; git ls-remote https://github.com/XHmu/HMS-Creative-Engine.git HEAD
Write-Output '=== PyPI'; Invoke-WebRequest https://pypi.org/simple/ -UseBasicParsing -TimeoutSec 8 | Select-Object StatusCode
Write-Output '=== npm'; npm.cmd ping --registry=https://registry.npmjs.org/
