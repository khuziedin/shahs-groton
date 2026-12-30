@echo off
cd /d "%~dp0"
rem If the server already answers on port 8080, do nothing.
python -c "import socket;socket.create_connection(('127.0.0.1',8080),2).close()" >nul 2>&1
if %errorlevel%==0 exit /b 0
rem Not running -> launch it in a minimized window.
start "Shahs Server" /min cmd /c "%~dp0RUN-SERVER.bat"
exit /b 0
