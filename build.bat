@echo off
chcp 65001 > nul
:: 喵时纪程 打包脚本（地基优化版 v2.0.0）
:: 说明：新版仅依赖 Python 标准库 + tkinter，无需 pandas/sklearn/scipy/numpy
:: 打包前请确认已用 Python 3.8 64位 环境（含 tkinter），并已安装 PyInstaller

echo ======================================
echo  喵时纪程 打包
echo ======================================
echo.

:: 优先用 spec 打包（与验证时一致，参数最稳）
pyinstaller --clean --noconfirm "喵时纪程.spec"

if errorlevel 1 (
    echo.
    echo 打包失败！
    pause
    exit /b 1
)

echo.
echo ======================================
echo  构建完成！
echo ======================================
echo 可执行文件位于 dist\喵时纪程.exe
echo.
echo 打包后请做两件事：
echo   1. 把新的 event_classifier.model / work_events.csv / contacts_departments.csv
echo      复制到 dist\ （若数据有更新）
echo   2. 重新计算 exe 的 sha256 与 size，回填 version.json
pause
