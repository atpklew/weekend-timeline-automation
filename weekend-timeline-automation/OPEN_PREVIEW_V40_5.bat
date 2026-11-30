@echo off
cd /d "%~dp0"
if not exist "examples\Weekend_Timeline_V40_5_Automation_First_Preview.xlsx" (
  if exist ".venv\Scripts\python.exe" ".venv\Scripts\python.exe" "generate_preview.py"
)
if not exist "examples\Weekend_Timeline_V40_5_Automation_First_Preview.xlsx" (
  echo No illustrative preview is available. Run CHECK_V40_5.bat to generate it.
  pause
  exit /b 1
)
start "" "examples\Weekend_Timeline_V40_5_Automation_First_Preview.xlsx"
