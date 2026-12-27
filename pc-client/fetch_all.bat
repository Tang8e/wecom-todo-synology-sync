@echo off
cd /d "%~dp0"
chcp 936 >nul
if not exist "log" mkdir "log"
title WeCom Todo - Synology Client

set "PY=py -3"
for /f "delims=" %%P in ('py -3 -c "import sys,os;print(os.path.join(os.path.dirname(sys.executable),'pythonw.exe'))"') do set "PYW=%%P"
%PY% -c "import sys" >nul 2>&1
if %errorlevel% neq 0 (
    echo [ERROR] Python 3 not found. Install Python 3.12+ and check "Add Python to PATH".
    pause
    exit /b 1
)

set "FORCE_REFRESH="
if /I "%~1"=="--refresh-keys" set "FORCE_REFRESH=1"

net session >nul 2>&1
if %errorlevel% neq 0 (
    echo Requesting administrator privileges for reading WeCom local databases...
    if defined FORCE_REFRESH (
        powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -ArgumentList '--refresh-keys' -Verb RunAs"
    ) else (
        powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
    )
    exit /b
)

tasklist /FI "IMAGENAME eq WXWork.exe" | find /I "WXWork.exe" >nul
if %errorlevel% neq 0 echo [WARN] WXWork.exe not detected. Please launch and login WeCom first.

%PY% -c "import Crypto, zstandard" >nul 2>&1
if %errorlevel% neq 0 (
    echo [1/4] Installing dependencies...
    %PY% -m pip install --disable-pip-version-check "pycryptodome>=3.19,<4" "zstandard>=0.22,<1"
    if %errorlevel% neq 0 (
        echo [ERROR] pip install failed.
        pause
        exit /b 1
    )
)

echo.
if defined FORCE_REFRESH (
    echo [2/4] --refresh-keys: Refreshing WeCom database keys from process memory, 30-120s...
    %PY% collector\tools\find_wxwork_keys.py 2>>"log\startup_stderr.log"
    if %errorlevel% neq 0 echo [WARN] Key extraction failed; keeping existing data\wxwork_keys.json if present.
) else if exist "data\wxwork_keys.json" (
    echo [2/4] Existing wxwork_keys.json found; skipping memory scan; auto-refresh on decrypt failure.
) else (
    echo [2/4] No wxwork_keys.json found; refreshing WeCom database keys from process memory...
    %PY% collector\tools\find_wxwork_keys.py 2>>"log\startup_stderr.log"
    if %errorlevel% neq 0 echo [WARN] Key extraction failed; keeping existing data\wxwork_keys.json if present.
)
echo.
echo [3/4] Choose base date (first run), collect and sync...
%PY% base_date_picker.py
if %errorlevel% neq 0 exit /b 1
%PY% client.py --once 2>>"log\startup_stderr.log"

echo.
echo [4/4] Starting background daemon and todo window...
powershell -NoProfile -Command "$p = Get-CimInstance Win32_Process | Where-Object { $_.Name -like 'pythonw*' -and $_.CommandLine -like '*client.py*' }; if ($p) { Write-Host 'Daemon already running, skipped.' } else { Start-Process -FilePath '%PYW%' -ArgumentList 'client.py','--daemon' -WorkingDirectory '%~dp0' -WindowStyle Hidden }"
powershell -NoProfile -Command "$p = Get-CimInstance Win32_Process | Where-Object { $_.Name -like 'pythonw*' -and $_.CommandLine -like '*desktop_todo.py*' }; if ($p) { Write-Host 'Todo window already running, skipped.' } else { Start-Process -FilePath '%PYW%' -ArgumentList 'todo\desktop_todo.py' -WorkingDirectory '%~dp0' -WindowStyle Hidden }"

echo.
echo Done. 双击 stop_all.bat 可停止全部后台进程；需要重扫密钥请运行 fetch_all.bat --refresh-keys。
exit /b 0
