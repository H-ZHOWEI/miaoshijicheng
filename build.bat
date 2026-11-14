@echo off
chcp 65001 > nul
:: 高级打包脚本 - 喵时纪程
:: 注意：本脚本不会把 work_events.csv / contacts_departments.csv 打进 exe。
:: 数据文件由程序在运行时从 exe 同级目录读写，打进去既没用、还会把个人记录泄露给下载者。

:: 创建临时数据文件
if not exist work_events.csv (
    echo 日期,时间,联系人,联系人部门,事件描述,类型,备注 > work_events.csv
)
if not exist contacts_departments.csv (
    echo 联系人,部门 > contacts_departments.csv
)

echo 正在打包应用程序...
pyinstaller --onefile --windowed --noconsole ^
--name "喵时纪程" ^
--icon=application-note.ico ^
--add-data "application-note.ico;." ^
--hidden-import "pandas" ^
--hidden-import "sklearn" ^
--hidden-import "sklearn.utils" ^
--hidden-import "sklearn.utils._weight_vector" ^
--hidden-import "sklearn.neighbors._typedefs" ^
--hidden-import "sklearn.neighbors._quad_tree" ^
--hidden-import "sklearn.tree._utils" ^
--hidden-import "sklearn.utils._cython_blas" ^
--hidden-import "sklearn.utils._sorting" ^
--hidden-import "joblib" ^
--hidden-import "tkcalendar" ^
--hidden-import "babel.numbers" ^
--hidden-import "scipy" ^
--hidden-import "numpy" ^
--hidden-import "sklearn.externals.array_api_compat" ^
--hidden-import "sklearn.externals.array_api_compat.numpy" ^
--hidden-import "sklearn.externals.array_api_compat.numpy.fft" ^
--hidden-import "sklearn.utils._array_api" ^
--hidden-import "sklearn.utils._param_validation" ^
--hidden-import "sklearn.utils._chunking" ^
--collect-all "sklearn.externals" ^
--collect-all "sklearn.utils" ^
--collect-all "scipy._lib" ^
reminder_app.py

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
pause