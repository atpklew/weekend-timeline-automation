@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Run START_V40_5.bat or CONFIGURE_V40_5.bat first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" "scripts\diagnose_production.py"
set EXITCODE=%ERRORLEVEL%
echo.
if exist "release_diagnostics\production\on_cycle_releases.csv" start "" "release_diagnostics\production\on_cycle_releases.csv"
if exist "release_diagnostics\production\diagnostic_report.txt" notepad "release_diagnostics\production\diagnostic_report.txt"
exit /b %EXITCODE%
