$ErrorActionPreference='Stop'
$root=Split-Path -Parent $MyInvocation.MyCommand.Path
$mutex=New-Object Threading.Mutex($false,'Local\AutoTaobaoXhsWatchdog8766')
if(-not $mutex.WaitOne(0)){exit 0}
$logDir=Join-Path $root 'data\service-logs'
New-Item -ItemType Directory $logDir -Force|Out-Null
$python=Join-Path (Split-Path -Parent $root) '.venv\Scripts\python.exe'
$service=$null
function Write-Status($message){Add-Content -LiteralPath (Join-Path $logDir 'watchdog.log') -Encoding UTF8 -Value ((Get-Date -Format o)+' '+$message)}
try{
 Write-Status '守护程序启动'
 while($true){
  $ready=$false
  try{$state=Invoke-RestMethod 'http://127.0.0.1:8766/api/state' -TimeoutSec 4;$ready=$null -ne $state.accounts}catch{}
  if($ready){
   [IO.File]::WriteAllText((Join-Path $root 'data\heartbeat.json'),(@{checked=(Get-Date -Format o);status='running'}|ConvertTo-Json),[Text.UTF8Encoding]::new($false))
  }else{
   $listener=Get-NetTCPConnection -LocalPort 8766 -State Listen -ErrorAction SilentlyContinue
   if($listener){Write-Status '端口有监听但无响应，未强制终止，保留发布现场'}
   elseif($service -and -not $service.HasExited){Write-Status '服务正在启动，等待'}
   else{
    $stamp=Get-Date -Format yyyyMMdd-HHmmss
    Write-Status '服务未运行，启动服务'
    $service=Start-Process -FilePath $python -ArgumentList @('-u',(Join-Path $root 'server.py')) -WorkingDirectory $root -WindowStyle Hidden -RedirectStandardOutput (Join-Path $logDir ($stamp+'-stdout.log')) -RedirectStandardError (Join-Path $logDir ($stamp+'-stderr.log')) -PassThru
   }
  }
  Start-Sleep -Seconds 10
 }
}finally{$mutex.ReleaseMutex();$mutex.Dispose()}