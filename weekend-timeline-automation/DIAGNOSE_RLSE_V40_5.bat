@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Run START_V40_5.bat or CONFIGURE_V40_5.bat first.
  pause
  exit /b 1
)
set "RLSE=%~1"
if "%RLSE%"=="" set /p "RLSE=Enter the exact RLSE number: "
".venv\Scripts\python.exe" "scripts\diagnose_release.py" "%RLSE%"
set EXITCODE=%ERRORLEVEL%
echo.
if exist "release_diagnostics\exact_release\%RLSE%\release_fields.csv" start "" "release_diagnostics\exact_release\%RLSE%\release_fields.csv"
if exist "release_diagnostics\exact_release\%RLSE%\related_changes.csv" start "" "release_diagnostics\exact_release\%RLSE%\related_changes.csv"
if exist "release_diagnostics\exact_release\%RLSE%\diagnostic_report.txt" notepad "release_diagnostics\exact_release\%RLSE%\diagnostic_report.txt"
exit /b %EXITCODE%
