@echo off
setlocal
cd /d "%~dp0"
title Shah's Time Clock - SERVER (laptop)
set PORT=8080
:loop
echo [%date% %time%] starting Shah's server on port %PORT% ...
python app.py
echo [%date% %time%] server stopped - restarting in 3s  (close this window to stop)
timeout /t 3 /nobreak >nul
goto loop
