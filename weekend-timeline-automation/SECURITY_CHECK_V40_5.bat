@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Run CHECK_STARTUP_V40_5.bat first.
  pause
  exit /b 1
)
.venv\Scripts\python.exe -m pip install --disable-pip-version-check --retries 3 --timeout 90 -r requirements-dev.txt
if errorlevel 1 goto :fail
echo Running Bandit static security analysis...
.venv\Scripts\python.exe -m bandit -r src scripts -x tests -ll
if errorlevel 1 goto :fail
echo.
echo Auditing pinned runtime dependencies...
.venv\Scripts\python.exe -m pip_audit -r requirements.txt
if errorlevel 1 goto :fail
echo.
echo Security checks completed successfully.
exit /b 0
:fail
echo.
echo One or more security checks reported a problem. Review the output above.
pause
exit /b 1
