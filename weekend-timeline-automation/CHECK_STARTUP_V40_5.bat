@echo off
setlocal
cd /d "%~dp0"
where py >nul 2>nul
if not errorlevel 1 goto :py_launcher
python "scripts\bootstrap_v40_5.py" --check-only --no-browser
goto :finished
:py_launcher
py -3 "scripts\bootstrap_v40_5.py" --check-only --no-browser
:finished
set "EXITCODE=%ERRORLEVEL%"
if not "%EXITCODE%"=="0" pause
exit /b %EXITCODE%
