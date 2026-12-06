@echo off
setlocal
cd /d "%~dp0"
title Build Macro Studio
where py >nul 2>nul
if not errorlevel 1 (
  py -3 build_exe.py
) else (
  python build_exe.py
)
if errorlevel 1 (
  echo.
  echo Build did not complete. Read the error above or send a screenshot.
) else (
  echo.
  echo Finished. Open the App folder to find Macro Studio.exe.
)
pause
