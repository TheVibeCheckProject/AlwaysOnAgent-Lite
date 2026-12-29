@echo off
title AlwaysOnAgent Lite
cd /d "%~dp0\.."

echo ========================================================
echo          Starting AlwaysOnAgent Lite
echo ========================================================
echo.

where python >nul 2>nul
if %errorlevel% neq 0 (
    echo [ERROR] Python is not installed or not in PATH!
    echo Please install Python 3.10+ from https://python.org
    pause
    exit /b 1
)

python run.py %*
if %errorlevel% neq 0 (
    echo.
    echo Application exited with code %errorlevel%.
    pause
)
