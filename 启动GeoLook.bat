@echo off
title GeoLook Dashboard
cd /d D:\geolook-main

echo Checking if GeoLook is already running...
netstat -ano | findstr ":8765" | findstr "LISTENING" >nul
if %errorlevel%==0 (
  echo GeoLook is already running. Opening browser...
  start "" http://127.0.0.1:8765/
  echo You can close this window.
  exit /b 0
)

echo ==================================================
echo   GeoLook is starting...
echo   Browser will open at http://127.0.0.1:8765/
echo   Keep THIS window OPEN. Close it to stop the dashboard.
echo ==================================================
echo.

start "" powershell -NoProfile -Command "Start-Sleep -Seconds 3; Start-Process 'http://127.0.0.1:8765/'"
"C:\Users\Administrator\.workbuddy\binaries\python\envs\default\Scripts\python.exe" scripts\geo.py ui
echo.
echo Dashboard stopped.
pause
