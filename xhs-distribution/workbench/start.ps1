$ErrorActionPreference='Stop'
$root=Split-Path -Parent $MyInvocation.MyCommand.Path
$url='http://127.0.0.1:8766'
Start-Process powershell.exe -ArgumentList @('-NoProfile','-ExecutionPolicy','Bypass','-File',('"'+(Join-Path $root 'watchdog.ps1')+'"')) -WorkingDirectory $root -WindowStyle Hidden
$ready=$false
for($i=0;$i -lt 45;$i++){
 try{$r=Invoke-RestMethod "$url/api/state" -TimeoutSec 2;if($null -ne $r.accounts){$ready=$true;break}}catch{}
 Start-Sleep -Milliseconds 500
}
if(-not $ready){Write-Host '工作台启动失败，请查看 data\service-logs\watchdog.log';Read-Host '按回车关闭';exit 1}
try { Start-Process $url }
catch { Write-Host '工作台已启动，请在浏览器打开 http://127.0.0.1:8766'; Read-Host '按回车关闭' }
