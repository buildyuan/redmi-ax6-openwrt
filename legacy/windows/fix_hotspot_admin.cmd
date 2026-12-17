@echo off
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0fix_hotspot_admin.ps1"
type "%~dp0..\..\logs\fix_hotspot.log"
echo.
echo Press any key to close...
pause >nul
