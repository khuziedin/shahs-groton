@echo off
cd /d "%~dp0"
rem ============================================================
rem  Shah's server guardian - runs every 5 min + at login.
rem  Self-heals the three things that take the app down:
rem   1) laptop sleeping   2) app server stopped   3) funnel dropped
rem  Everything here is best-effort and silent; a failure in one
rem  step never blocks the others.
rem ============================================================

rem --- 1) Keep the laptop awake (reassert in case Windows reset it) ---
powercfg /change standby-timeout-ac 0 >nul 2>&1
powercfg /change hibernate-timeout-ac 0 >nul 2>&1
powercfg /change monitor-timeout-ac 0 >nul 2>&1

rem --- 2) Make sure the app answers on port 8080; relaunch if not ---
python -c "import socket;socket.create_connection(('127.0.0.1',8080),2).close()" >nul 2>&1
if not %errorlevel%==0 start "Shahs Server" /min cmd /c "%~dp0RUN-SERVER.bat"

rem --- 3) Make sure the Tailscale funnel is exposing it to the internet ---
rem Find the tailscale CLI (PATH first, then the default install location).
set "TS=tailscale"
where tailscale >nul 2>&1 || set "TS=C:\Program Files\Tailscale\tailscale.exe"
rem If the funnel isn't pointed at 8080, (re)enable it in the background.
"%TS%" funnel status 2>nul | find "8080" >nul 2>&1
if not %errorlevel%==0 "%TS%" funnel --bg 8080 >nul 2>&1

exit /b 0
