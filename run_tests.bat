@echo off
chcp 65001 >nul
cd /d "%~dp0"

echo ============================================
echo   一键运行全部测试
echo   平台与 V5 + M1 需求分析 + M5 任务规划 + M6 测试模块
echo ============================================
echo.

python --version >nul 2>&1
if errorlevel 1 (
    echo [错误] 未找到 Python，请先安装 Python 3.11+ 并加入 PATH。
    pause
    exit /b 1
)

python -c "import pytest" >nul 2>&1
if errorlevel 1 (
    echo 正在安装测试依赖 ...
    python -m pip install -r requirements.txt
    if errorlevel 1 (
        echo [错误] 依赖安装失败，请手动执行：python -m pip install -r requirements.txt
        pause
        exit /b 1
    )
)

python tests\quality_gate\run_all.py
echo.
echo 运行结束。看到“门禁结果：全部通过”就是成功。
pause
