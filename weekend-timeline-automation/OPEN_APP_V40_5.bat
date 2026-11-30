@echo off
setlocal
cd /d "%~dp0"
if exist ".runtime\app_url.txt" goto :open_app
echo V40.5 is not running. Start it with START_V40_5.bat.
pause
exit /b 1
:open_app
set /p APP_URL=<".runtime\app_url.txt"
start "" "%APP_URL%"
exit /b 0
