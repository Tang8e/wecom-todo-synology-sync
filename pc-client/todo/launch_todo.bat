@echo off
cd /d "%~dp0"
where pythonw >nul 2>nul
if %errorlevel%==0 (
    start "" pythonw desktop_todo.py
) else (
    start "" py -3w desktop_todo.py
)
