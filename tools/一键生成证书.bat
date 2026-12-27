@echo off
cd /d "%~dp0.."
chcp 936 >nul
title WeCom Todo - Generate mTLS Certificates

echo ============================================
echo  企业微信待办 - 群晖协同版  mTLS 证书一键生成
echo ============================================
echo.

py -3 --version >nul 2>&1
if %errorlevel% neq 0 (
    echo [错误] 未找到 Python 3，请先安装 Python 3 并勾选 Add Python to PATH，然后重新双击本文件
    pause
    exit /b 1
)

set "OPENSSL_EXE="
where openssl >nul 2>&1
if %errorlevel% equ 0 (
    for /f "delims=" %%i in ('where openssl 2^>nul') do if not defined OPENSSL_EXE set "OPENSSL_EXE=%%i"
)

if not defined OPENSSL_EXE (
    for %%p in (
        "%ProgramFiles%\Git\usr\bin\openssl.exe"
        "%ProgramFiles(x86)%\Git\usr\bin\openssl.exe"
        "%LOCALAPPDATA%\Programs\Git\usr\bin\openssl.exe"
    ) do (
        if exist "%%~p" if not defined OPENSSL_EXE set "OPENSSL_EXE=%%~p"
    )
)

if not defined OPENSSL_EXE (
    for /f "delims=" %%i in ('where /r "%USERPROFILE%\.workbuddy\binaries\PortableGit" openssl.exe 2^>nul') do (
        if not defined OPENSSL_EXE set "OPENSSL_EXE=%%i"
    )
)

if not defined OPENSSL_EXE (
    for /f "delims=" %%i in ('where /r "%LOCALAPPDATA%\Programs\WorkBuddy" openssl.exe 2^>nul') do (
        if not defined OPENSSL_EXE set "OPENSSL_EXE=%%i"
    )
)

if defined OPENSSL_EXE (
    echo 已找到 OpenSSL: %OPENSSL_EXE%
) else (
    echo 未找到 OpenSSL，脚本将尝试自动搜索其他安装目录。
    echo 若仍失败，请先安装 Git for Windows: https://git-scm.com/download/win
)

echo.
set /p NAS_IP="请输入群晖 NAS 局域网 IP (默认 192.168.1.100): "
if "%NAS_IP%"=="" set "NAS_IP=192.168.1.100"
set /p NAS_DOMAIN="请输入连接域名 (默认 your-nas.example.com，多个域名用逗号分隔): "
if "%NAS_DOMAIN%"=="" set "NAS_DOMAIN=your-nas.example.com"
set /p CERT_PWD="请设置客户端证书口令 (请牢记，需同步填入手机端配置): "
if "%CERT_PWD%"=="" (
    echo [错误] 证书口令不能为空
    pause
    exit /b 1
)

echo.
if defined OPENSSL_EXE (
    py -3 server\tools\gen_certs.py --nas-ip "%NAS_IP%" --dns "%NAS_DOMAIN%" --password "%CERT_PWD%" --openssl "%OPENSSL_EXE%" --force
) else (
    py -3 server\tools\gen_certs.py --nas-ip "%NAS_IP%" --dns "%NAS_DOMAIN%" --password "%CERT_PWD%" --force
)
set "RC=%errorlevel%"
echo.
if %RC% neq 0 (
    echo [错误] 证书生成失败，错误码 %RC%。请把上面的报错发给 AI 助手排查。
    pause
    exit /b %RC%
)

echo 证书已生成并分发到两端。
echo 下一步：按 README.md 第 3.2 节把 server\ 上传到群晖映射目录并启动 Docker（端口 60443）；
echo         手机端 assets 已更新，需要重新编译 APK 并安装。
pause
