@echo off
cd /d "%~dp0"
chcp 65001 >nul
set "PY=python"
py -3 -c "import sys" >nul 2>&1
if %errorlevel%==0 set "PY=py -3"

%PY% -c "import sys; sys.path.insert(0, '..'); import config; config.sync_tools_config()"

echo [1/3] Decrypting local databases...
%PY% tools\decrypt_wxwork_db.py
echo.
echo [2/3] Exporting messages to JSON...
%PY% tools\export_wxwork_messages.py --formats json
echo.
echo [3/3] Syncing new messages to state\inbox.json...
%PY% sync_to_inbox.py --source-dir "..\data\wxwork_export"
pause
