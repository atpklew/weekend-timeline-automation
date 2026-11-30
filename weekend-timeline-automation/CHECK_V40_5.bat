@echo off
setlocal
cd /d "%~dp0"
call "CHECK_STARTUP_V40_5.bat"
if errorlevel 1 goto :fail
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check --retries 3 --timeout 90 -r requirements-dev.txt
if errorlevel 1 goto :fail
".venv\Scripts\python.exe" "scripts\check_v40_5.py"
if errorlevel 1 goto :fail
exit /b 0
:fail
echo.
echo V40.5 validation failed. Review the output above.
pause
exit /b 1
