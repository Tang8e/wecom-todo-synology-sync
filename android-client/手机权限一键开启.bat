@echo off
chcp 65001 >nul
cd /d "%~dp0"
set "PY=C:\Users\Administrator\AppData\Local\Programs\Python\Launcher\py.exe"
if exist "%PY%" (
    "%PY%" -3 "%~dp0grant_phone_permissions.py"
) else (
    py -3 "%~dp0grant_phone_permissions.py" || python "%~dp0grant_phone_permissions.py"
)
echo.
pause
