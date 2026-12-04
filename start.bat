@echo off
REM Double-click this file to start the healthOS demo on Windows.
REM It always runs from the folder this file is in, so you don't need to "cd" anywhere.
cd /d "%~dp0"
title healthOS demo

where python >nul 2>nul
if errorlevel 1 (
  where py >nul 2>nul
  if errorlevel 1 (
    echo Python is not installed. Get it from https://www.python.org/downloads/
    echo During setup, tick "Add python.exe to PATH". Then double-click this file again.
    pause
    exit /b 1
  )
  set PY=py
) else (
  set PY=python
)

echo Installing / checking requirements (first run takes a minute)...
%PY% -m pip install --quiet --disable-pip-version-check -r requirements.txt
if errorlevel 1 (
  echo Could not install requirements. Copy the error above and send it to the team.
  pause
  exit /b 1
)

if not exist "data\synthetic\manifest.json" (
  echo Creating 60 fake faxes...
  %PY% -m pharmafax.synthetic --n 60 --seed 42
)

echo.
echo Starting healthOS at http://127.0.0.1:8000
echo Your browser will open in a few seconds. Keep this window open while you use the app.
echo To stop: close this window, or press Ctrl+C.
echo.
start "" /b cmd /c "timeout /t 4 >nul & start http://127.0.0.1:8000"
%PY% -m uvicorn pharmafax.app:create_app --factory
pause
