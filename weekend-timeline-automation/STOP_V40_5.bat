@echo off
setlocal
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" goto :venv_launcher
where py >nul 2>nul
if not errorlevel 1 goto :py_launcher
echo No V40.5 Python environment was found.
exit /b 0
:venv_launcher
".venv\Scripts\python.exe" "scripts\stop_v40_5.py"
exit /b %ERRORLEVEL%
:py_launcher
py -3 "scripts\stop_v40_5.py"
exit /b %ERRORLEVEL%
