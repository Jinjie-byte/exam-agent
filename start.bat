@echo off
chcp 65001 >nul
title Exam Agent
cd /d "%~dp0"

set "PY="
where python >nul 2>nul && set "PY=python"
if not defined PY if exist "C:\python\python.exe" set "PY=C:\python\python.exe"
if not defined PY if exist "%LOCALAPPDATA%\Programs\Python\Python313\python.exe" set "PY=%LOCALAPPDATA%\Programs\Python\Python313\python.exe"
if not defined PY (
    echo [!] python not found
    pause
    exit /b 1
)

"%PY%" exam_agent.py %*
pause
