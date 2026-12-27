@echo off
cd /d "%~dp0"
chcp 936 >nul
title WeCom Todo - Restart All

net session >nul 2>&1
if %errorlevel% neq 0 (
    echo Requesting administrator privileges...
    powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
    exit /b
)

for /f "delims=" %%P in ('py -3 -c "import sys,os;print(os.path.join(os.path.dirname(sys.executable),'pythonw.exe'))"') do set "PYW=%%P"
if not exist "%PYW%" (
    echo [ERROR] pythonw.exe not found: %PYW%
    pause
    exit /b 1
)

echo [1/3] Stopping desktop client daemon and todo window...
powershell -NoProfile -Command "Get-CimInstance Win32_Process | Where-Object { ($_.Name -like 'python*') -and ($_.CommandLine -like '*client.py*' -or $_.CommandLine -like '*desktop_todo.py*' -or $_.CommandLine -like '*auto_watch.py*') } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }"
taskkill /F /IM pythonw.exe >nul 2>&1
timeout /t 1 /nobreak >nul

echo [2/3] Starting daemon (client.py --daemon)...
start "" "%PYW%" client.py --daemon
timeout /t 1 /nobreak >nul

echo [3/3] Starting todo window (todo\desktop_todo.py)...
start "" "%PYW%" todo\desktop_todo.py
echo Restart done. PYW=%PYW%
