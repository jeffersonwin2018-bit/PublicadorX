@echo off
rem Doble clic: instala lo necesario, deja PublicadorX encendido y lo abre en el navegador.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0iniciar.ps1" -Servicio %*
if errorlevel 1 pause
