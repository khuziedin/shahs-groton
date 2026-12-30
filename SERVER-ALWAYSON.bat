@echo off
setlocal
cd /d "%~dp0"
title Shah's server - keep running (one-time setup)
echo.
echo   Making the Shah's server auto-start on boot and stay running.
echo   (Run this as Administrator for best results.)
echo.
rem 1) Never sleep / hibernate on AC power, so the server stays reachable.
powercfg /change standby-timeout-ac 0 >nul 2>&1
powercfg /change hibernate-timeout-ac 0 >nul 2>&1
powercfg /change monitor-timeout-ac 0 >nul 2>&1
rem 2) Start the server at login.
schtasks /create /tn "ShahsServerLogon" /tr "'%~dp0server-guard.bat'" /sc onlogon /rl highest /f >nul 2>&1
rem 3) Re-check every 5 minutes and restart it if it ever stops.
schtasks /create /tn "ShahsServerGuard" /tr "'%~dp0server-guard.bat'" /sc minute /mo 5 /rl highest /f >nul 2>&1
rem 4) Make sure it's running right now.
call "%~dp0server-guard.bat"
echo.
echo   ============================================================
echo    Done. The laptop now looks after itself:
echo      - starts the server automatically when you log in
echo      - re-checks every 5 minutes and restarts the server if it stops
echo      - re-enables the Tailscale funnel if the remote link drops
echo      - keeps the laptop from sleeping on AC power
echo    You can close any extra server windows; one stays running minimized.
echo    NOTE: keep the laptop logged in (don't sign out) so the guard runs.
echo   ============================================================
echo.
echo   To turn OFF auto-start later:
echo      schtasks /delete /tn ShahsServerLogon /f
echo      schtasks /delete /tn ShahsServerGuard /f
echo.
pause
