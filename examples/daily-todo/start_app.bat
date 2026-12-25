@echo off
cd /d "%~dp0"
set "PY=python"
if exist ".venv\Scripts\python.exe" set "PY=.venv\Scripts\python.exe"
echo Starting Daily Todo at http://127.0.0.1:5050/
"%PY%" app.py
echo.
echo Daily Todo stopped.
pause
