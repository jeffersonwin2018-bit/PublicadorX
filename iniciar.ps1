# Instala lo necesario la primera vez y abre el estudio en Windows.
#   .\iniciar.ps1             arranca en esta ventana
#   .\iniciar.ps1 -IA         anade OCR y transcripcion local
#   .\iniciar.ps1 -Servicio   arranca al iniciar sesion (lo usa PublicadorX.bat)
param([switch]$IA, [switch]$Servicio)
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot

# Instala con winget, el instalador de Microsoft incluido en Windows 10 y 11.
function Install-Tool($Id, $Name) {
  if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
    throw "Falta $Name. Actualiza 'Instalador de aplicacion' en Microsoft Store y repite."
  }
  Write-Host "Instalando $Name. Puede tardar unos minutos."
  winget install --id $Id -e --source winget --silent --accept-package-agreements --accept-source-agreements | Out-Host
  # Esta ventana no ve los programas nuevos hasta releer PATH.
  $found = 'Machine', 'User' | ForEach-Object { [Environment]::GetEnvironmentVariable('Path', $_) } | Where-Object { $_ }
  $env:Path = (@($env:Path) + $found) -join [IO.Path]::PathSeparator
}
function Test-Python {
  if (-not (Get-Command py -ErrorAction SilentlyContinue)) { return $false }
  try { py -3.12 -c 'import sys' 2>$null | Out-Null } catch { return $false }
  return $LASTEXITCODE -eq 0
}
function Test-Studio {
  try { return (Invoke-WebRequest 'http://127.0.0.1:8765/health' -UseBasicParsing -TimeoutSec 3).StatusCode -eq 200 } catch { return $false }
}

if (Test-Studio) {
  Write-Host 'PublicadorX ya esta en marcha: http://127.0.0.1:8765'
  Start-Process 'http://127.0.0.1:8765'
  return
}
if (-not ((Get-Command ffmpeg -ErrorAction SilentlyContinue) -and (Get-Command ffprobe -ErrorAction SilentlyContinue))) {
  Install-Tool 'Gyan.FFmpeg' 'FFmpeg'
  if (-not (Get-Command ffprobe -ErrorAction SilentlyContinue)) { throw 'FFmpeg no quedo disponible. Cierra esta ventana y repite.' }
}
$python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if (-not (Test-Path $python)) {
  if (-not (Test-Python)) { Install-Tool 'Python.Python.3.12' 'Python 3.12' }
  if (-not (Test-Python)) { throw 'Python 3.12 no quedo disponible. Cierra esta ventana y repite.' }
  py -3.12 -m venv .venv; if ($LASTEXITCODE) { throw 'No se pudo preparar Python 3.12.' }
}
$mark = '.venv\instalado.txt'
if (-not (Test-Path $mark) -or (Get-FileHash requirements.txt).Hash -ne (Get-FileHash $mark).Hash) {
  Write-Host 'Instalando componentes. Solo ocurre la primera vez.'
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
  $program = Join-Path $PSScriptRoot '.venv\Scripts\pythonw.exe'
  try {
    $action = New-ScheduledTaskAction -Execute $program -Argument $arguments -WorkingDirectory $PSScriptRoot
    $trigger = New-ScheduledTaskTrigger -AtLogOn -User "$env:USERDOMAIN\$env:USERNAME"
    $options = New-ScheduledTaskSettingsSet -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) -ExecutionTimeLimit ([TimeSpan]::Zero) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
    Register-ScheduledTask -TaskName 'PublicadorX' -Action $action -Trigger $trigger -Settings $options -Force | Out-Null
    Start-ScheduledTask -TaskName 'PublicadorX'
  } catch {
    # Sin permiso para crear tareas: acceso directo en la carpeta de Inicio del usuario.
    $link = (New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path ([Environment]::GetFolderPath('Startup')) 'PublicadorX.lnk'))
    $link.TargetPath = $program
    $link.Arguments = $arguments
    $link.WorkingDirectory = $PSScriptRoot
    $link.Save()
    Start-Process $program -ArgumentList $arguments -WorkingDirectory $PSScriptRoot
  }
  foreach ($n in 1..30) { if (Test-Studio) { break }; Start-Sleep 1 }
  if (-not (Test-Studio)) { throw 'PublicadorX no respondio. Ejecuta .\iniciar.ps1 sin opciones para ver el error.' }
  Write-Host 'Listo: http://127.0.0.1:8765'
  Start-Process 'http://127.0.0.1:8765'
  return
}
Write-Host 'Abre http://127.0.0.1:8765  (deja esta ventana abierta)'
& $python $arguments.Split(' ')
