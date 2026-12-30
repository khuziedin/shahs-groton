@echo off
setlocal
cd /d "%~dp0"
title Shah's Time Clock - server setup (one time)
echo.
echo   Setting up the Shah's time-clock SERVER on this laptop.
echo.
set "PY=python"
where python >nul 2>nul || set "PY=py -3"
echo   Installing dependencies (flask, waitress, tzdata)...
%PY% -m pip install --quiet flask waitress tzdata openpyxl ecdsa
if errorlevel 1 ( echo   pip install failed. & pause & exit /b 1 )
echo.
echo   Pulling the LIVE database from the tablet...
%PY% pull_db.py %*
if errorlevel 1 (
  echo.
  echo   Could not auto-pull the database. Retry with your tablet URL + token:
  echo       python pull_db.py  https://your-tablet.ts.net  YOUR_TOKEN
  pause
  exit /b 1
)
echo.
echo   ============================================================
echo    Setup done.  Start the server with:   RUN-SERVER.bat
echo    Then on THIS laptop open:  http://localhost:8080
echo   ============================================================
echo.
pause
