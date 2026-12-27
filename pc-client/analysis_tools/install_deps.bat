@echo off
cd /d "%~dp0"
chcp 65001 >nul
set "PY=python"
py -3 -c "import sys" >nul 2>&1
if %errorlevel%==0 set "PY=py -3"
echo Installing offline dependencies from deps\ ...
%PY% -m pip install --no-index --find-links "deps" -r "requirements.txt"
if %errorlevel% neq 0 (
    echo [ERROR] Offline install failed.
    pause
    exit /b 1
)
echo.
echo Done.
pause
