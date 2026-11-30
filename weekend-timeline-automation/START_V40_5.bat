@echo off
setlocal
cd /d "%~dp0"
where py >nul 2>nul
if not errorlevel 1 goto :py_launcher
where python >nul 2>nul
if not errorlevel 1 goto :python_launcher
echo Python 3 was not found. Install the ATPCO-approved Python 3 runtime, then rerun this file.
pause
exit /b 1
:py_launcher
py -3 "scripts\bootstrap_v40_5.py"
goto :finished
:python_launcher
python "scripts\bootstrap_v40_5.py"
:finished
set "EXITCODE=%ERRORLEVEL%"
if not "%EXITCODE%"=="0" pause
exit /b %EXITCODE%
