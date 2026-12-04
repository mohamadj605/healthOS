@echo off
REM Double-click to start the healthOS demo on Windows.
REM Runs from this file's own folder, so no "cd" is needed.
cd /d "%~dp0"
title healthOS demo

if not exist "run.py" (
  echo.
  echo  PROBLEM: run.py was not found next to start.bat.
  echo  If you opened the ZIP without extracting it, right-click the ZIP,
  echo  choose "Extract All...", open the extracted folder and run start.bat there.
  echo.
  pause
  exit /b 1
)

REM Prefer the "py" launcher: it avoids the Microsoft Store "python" shortcut.
where py >nul 2>nul
if not errorlevel 1 (
  py -3 run.py
  goto done
)
python -c "import sys" >nul 2>nul
if not errorlevel 1 (
  python run.py
  goto done
)

echo.
echo  PROBLEM: Python is not installed (or only the Microsoft Store shortcut is).
echo  Install it from https://www.python.org/downloads/
echo  During setup, tick "Add python.exe to PATH". Then double-click start.bat again.
echo.

:done
echo.
pause
