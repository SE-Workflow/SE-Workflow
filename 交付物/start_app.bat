@echo off
set "APP_DIR="
for /d %%D in ("%~dp0*") do if exist "%%D\app.py" set "APP_DIR=%%D"
if not defined APP_DIR (
  echo Could not find the Daily Todo app folder.
  pause
  exit /b 1
)
cd /d "%APP_DIR%"
set "PY=python"
if exist ".venv\Scripts\python.exe" set "PY=.venv\Scripts\python.exe"
echo Starting Daily Todo at http://127.0.0.1:5050/
"%PY%" app.py
echo.
echo Daily Todo stopped.
pause
