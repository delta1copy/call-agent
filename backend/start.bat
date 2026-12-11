@echo off
chcp 65001 >nul
cd /d "%~dp0"
title Calling Agent Backend - designed by charan
echo Calling Agent backend start avuthundhi...
echo Browser lo open chey:  http://127.0.0.1:8765
echo Aapadaniki ee window lo Ctrl+C nokku.
echo.
where python >nul 2>nul
if errorlevel 1 (
  echo Python kanipinchaledhu. python.org nunchi Python install chesi,
  echo install appudu "Add Python to PATH" tick chey. Tarvatha malli ee file nokku.
  pause
  exit /b 1
)
if not defined HOST set HOST=127.0.0.1
if not defined PORT set PORT=8765
python server.py
echo.
echo Backend aagindhi.
pause
