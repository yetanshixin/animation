@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

net session >nul 2>&1
if errorlevel 1 (
    echo 正在请求管理员权限...
    powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
    exit /b
)

echo.
echo ==========================================
echo  Cloudflare 优选 IP - 应用到 hosts
echo ==========================================
echo.

set PY=
where py >nul 2>&1 && set PY=py
if "%PY%"=="" (where python >nul 2>&1 && set PY=python)
if "%PY%"=="" (
    echo [错误] 找不到 Python，请先安装或加入 PATH
    pause
    exit /b 1
)

%PY% "%~dp0optimize_ip.py" --fast --apply
echo.
pause
