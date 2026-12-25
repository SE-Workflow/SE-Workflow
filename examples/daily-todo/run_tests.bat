@echo off
cd /d "%~dp0"
set "PY=python"
if exist ".venv\Scripts\python.exe" set "PY=.venv\Scripts\python.exe"
echo Running Daily Todo tests...
"%PY%" -m pytest -q
echo.
echo Tests finished.
pause
