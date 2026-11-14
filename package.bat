@echo off
chcp 65001 > nul
:: 高级打包脚本 - 喵时纪程

echo 正在打包应用程序...
pyinstaller --onefile --windowed --noconsole ^
--name "喵时纪程" ^
--icon=application-note.ico ^
--add-data "application-note.ico;." ^
--hidden-import "tkcalendar" ^
--hidden-import "babel.numbers" ^
--hidden-import "scipy._lib.array_api_compat" ^
--hidden-import "scipy._lib.array_api_compat.numpy" ^
--hidden-import "scipy._lib.array_api_compat.numpy.fft" ^
--hidden-import "scipy.sparse._sputils" ^
--hidden-import "scipy._lib._util" ^
--hidden-import "scipy._lib._array_api" ^
--collect-data "scipy" ^
--collect-data "sklearn" ^
reminder_app.py

if errorlevel 1 (
    echo 打包失败！
    pause
    exit /b 1
)

xcopy /Y application-note.ico dist\ > nul

echo.
echo ======================================
echo  构建完成！
echo ======================================
echo 可执行文件位于 dist\喵时纪程.exe
pause