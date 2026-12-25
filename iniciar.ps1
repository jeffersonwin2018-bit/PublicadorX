# Instala lo necesario la primera vez y abre el estudio en Windows.
#   .\iniciar.ps1             arranca en esta ventana
#   .\iniciar.ps1 -IA         anade OCR y transcripcion local
#   .\iniciar.ps1 -Servicio   arranca al iniciar sesion (Programador de tareas)
param([switch]$IA, [switch]$Servicio)
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot

foreach ($tool in 'ffmpeg', 'ffprobe') {
  if (-not (Get-Command $tool -ErrorAction SilentlyContinue)) {
    throw "Falta $tool. Instalalo con: winget install Gyan.FFmpeg  (y abre una ventana nueva)"
  }
}
$python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if (-not (Test-Path $python)) { py -3.12 -m venv .venv; if ($LASTEXITCODE) { throw 'Se necesita Python 3.12.' } }
$mark = '.venv\instalado.txt'
if (-not (Test-Path $mark) -or (Get-FileHash requirements.txt).Hash -ne (Get-FileHash $mark).Hash) {
  & $python -m pip install -q -r requirements.txt
  if ($LASTEXITCODE) { throw 'No se pudieron instalar las dependencias.' }
  Copy-Item requirements.txt $mark
}
if ($IA) {
  & $python -m pip install -q -r requirements-ai.txt
  if ($LASTEXITCODE) { throw 'No se pudo instalar la IA local.' }
}

$arguments = '-m uvicorn app:app --host 127.0.0.1 --port 8765 --no-access-log --no-use-colors'
if ($Servicio) {
  $action = New-ScheduledTaskAction -Execute (Join-Path $PSScriptRoot '.venv\Scripts\pythonw.exe') -Argument $arguments -WorkingDirectory $PSScriptRoot
  $trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
  $options = New-ScheduledTaskSettingsSet -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) -ExecutionTimeLimit ([TimeSpan]::Zero) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
  Register-ScheduledTask -TaskName 'PublicadorX' -Action $action -Trigger $trigger -Settings $options -Force | Out-Null
  Start-ScheduledTask -TaskName 'PublicadorX'
  Write-Host 'Listo: http://127.0.0.1:8765'
  return
}
Write-Host 'Abre http://127.0.0.1:8765'
& $python $arguments.Split(' ')
