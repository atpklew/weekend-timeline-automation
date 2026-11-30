@echo off
setlocal
cd /d "%~dp0"
call "STOP_V40_5.bat"
if errorlevel 1 exit /b %ERRORLEVEL%
if exist ".venv" rmdir /s /q ".venv"
if exist ".runtime" rmdir /s /q ".runtime"
if exist "logs\server.out.log" del /q "logs\server.out.log"
if exist "logs\server.err.log" del /q "logs\server.err.log"
echo.
echo Python environment reset. Production credentials, signing key, database, history, and artifacts were kept.
echo Run START_V40_5.bat to rebuild and start.
pause
