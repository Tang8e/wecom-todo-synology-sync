@echo off
chcp 65001 >nul
cd /d "%~dp0"
py -3 "%~dp0grant_phone_permissions.py" || python "%~dp0grant_phone_permissions.py"
echo.
pause
