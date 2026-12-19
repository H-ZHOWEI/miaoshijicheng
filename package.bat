@echo off
chcp 65001 > nul
:: 精简打包脚本 - 喵时纪程 v2.0.2
:: v2.0.0 起程序仅依赖 Python 标准库 + tkinter（pandas/scikit-learn/scipy/numpy 已全部移除），
:: 打包统一走 spec 文件，与仓库 dist\喵时纪程.exe 的构建方式一致（与 build.bat 等价）。
:: 注意：本脚本不会把 work_events.csv / contacts_departments.csv / *.model 打进 exe。
:: 数据文件由程序在运行时从 exe 同级目录读写，打进去既没用、还会把个人记录泄露给下载者。

echo 正在打包应用程序...
pyinstaller --clean --noconfirm "喵时纪程.spec"

if errorlevel 1 (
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
echo 发版提醒：重新计算 exe 的 sha256 与 size，回填 version.json（根目录与 dist\ 各一份）
pause
