@echo off
setlocal
cd /d "%~dp0"

echo ================================================================
echo Weekend Timeline Automation V40.5 - FULL RUNNABLE PROJECT
echo Project: "%CD%"
echo ================================================================
echo.

if not exist "requirements.txt" (
  echo ERROR: This folder is incomplete. requirements.txt is missing.
  echo You may have opened a patch-only folder instead of the full project.
  echo Extract WEEKEND_TIMELINE_V40_5_FULL_RUNNABLE_PROJECT.zip and run RUN_THIS.bat there.
  echo.
  pause
  exit /b 2
)

if not exist "src\weekend_timeline" (
  echo ERROR: This folder is incomplete. src\weekend_timeline is missing.
  echo Extract the FULL RUNNABLE PROJECT ZIP again.
  echo.
  pause
  exit /b 3
)

call "START_V40_5.bat"
set EXIT_CODE=%ERRORLEVEL%
if not "%EXIT_CODE%"=="0" (
  echo.
  echo V40.5 exited with code %EXIT_CODE%.
  echo Review the message above, then press any key.
  pause >nul
)
exit /b %EXIT_CODE%
