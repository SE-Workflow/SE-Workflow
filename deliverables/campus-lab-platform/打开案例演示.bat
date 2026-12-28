@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

echo ============================================
echo   校园实验室设备预约与安全管理平台
echo   案例演示一键启动
echo ============================================
echo.

python --version >nul 2>&1
if errorlevel 1 (
    echo [错误] 未找到 Python，请先安装 Python 3.10+ 并加入 PATH。
    pause
    exit /b 1
)

python -c "import flask, openpyxl" >nul 2>&1
if errorlevel 1 (
    echo 正在安装依赖（首次运行可能需要几分钟）...
    python -m pip install -r requirements.txt
    if errorlevel 1 (
        echo [错误] 依赖安装失败，请手动执行：python -m pip install -r requirements.txt
        pause
        exit /b 1
    )
)

netstat -ano | findstr /R /C:":5001 .*LISTENING" >nul
if errorlevel 1 (
    echo 正在启动平台服务（端口 5001）...
    start "Campus Lab Platform" /min /D "%~dp0" cmd /k python app.py
) else (
    echo 检测到平台已在运行。
)

set "READY="
for /L %%i in (1,1,30) do (
    if not defined READY (
        netstat -ano | findstr /R /C:":5001 .*LISTENING" >nul
        if not errorlevel 1 (
            set "READY=1"
        ) else (
            ping -n 2 127.0.0.1 >nul
        )
    )
)

if not defined READY (
    echo.
    echo [错误] 平台未能在 30 秒内启动。
    echo 请查看最小化的服务窗口，或手动运行 python app.py 排查。
    pause
    exit /b 1
)

if /I "%~1"=="--no-browser" goto :finished
start "" "http://127.0.0.1:5001/case"

:finished
echo.
echo 案例页：http://127.0.0.1:5001/case
echo 登录页：http://127.0.0.1:5001/login
echo 演示账号统一口令：Demo@123
echo 服务窗口标题：Campus Lab Platform（关闭该窗口可停止平台）
echo.
ping -n 3 127.0.0.1 >nul
endlocal
