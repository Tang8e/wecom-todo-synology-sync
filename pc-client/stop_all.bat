@echo off
cd /d "%~dp0"
chcp 936 >nul
title WeCom Todo - Stop All

echo Stopping desktop client daemon and todo window...
powershell -NoProfile -Command "Get-CimInstance Win32_Process | Where-Object { ($_.Name -like 'python*') -and ($_.CommandLine -like '*client.py*' -or $_.CommandLine -like '*desktop_todo.py*' -or $_.CommandLine -like '*auto_watch.py*') } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }"
echo.
echo All background processes stopped. Double-click fetch_all.bat to restart.
exit /b 0
