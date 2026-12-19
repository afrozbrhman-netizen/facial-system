@echo off
title Attendance Studio 2.0 - Desktop Application
cd /d "%~dp0"
echo =================================================================
echo   Starting Attendance Studio Desktop Application (Tkinter GUI)...
echo =================================================================
where python >nul 2>nul
if %ERRORLEVEL% EQU 0 (
    python main.py
) else (
    "%LOCALAPPDATA%\Programs\Python\Python310\python.exe" main.py
)
pause
