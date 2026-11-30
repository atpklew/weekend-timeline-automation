@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Run START_V40_5.bat at least once before creating a backup.
  pause
  exit /b 1
)
for /f "delims=" %%F in ('".venv\Scripts\python.exe" "scripts\backup_v40.py" --base "%CD%"') do set BACKUP_FILE=%%F
if not defined BACKUP_FILE goto :fail
echo Backup created:
echo %BACKUP_FILE%
echo Store this backup only on an approved encrypted location.
start "" "%BACKUP_FILE%"
exit /b 0
:fail
echo Backup failed.
pause
exit /b 1
