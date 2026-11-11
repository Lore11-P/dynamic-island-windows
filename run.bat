@echo off
setlocal
cd /d "%~dp0"
if exist ".venv\Scripts\pythonw.exe" (
  start "" ".venv\Scripts\pythonw.exe" -m dynamic_island %*
) else (
  start "" pythonw -m dynamic_island %*
)
endlocal
