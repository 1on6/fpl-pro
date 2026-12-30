@echo off
chcp 65001 >nul
title FPL Pro Arabia
if exist "%~dp0server.py" (
    cd /d "%~dp0"
) else (
    cd /d "C:\OMARAI\fpl-pro-arabia"
)
echo Starting FPL Pro Arabia on http://localhost:8080 ...
start "" cmd /c "timeout /t 2 /nobreak >nul && start http://localhost:8080"
python server.py
pause
