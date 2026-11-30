@echo off
cd /d "%~dp0"
for /f "delims=" %%F in ('dir /b /o-d "latest\*.xlsx" 2^>nul') do (
  start "" "latest\%%F"
  exit /b 0
)
echo No final timeline is available yet.
pause
