# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_data_files

datas = [('application-note.ico', '.')]
datas += collect_data_files('scipy')
datas += collect_data_files('sklearn')


a = Analysis(
    ['reminder_app.py'],
    pathex=[],
    binaries=[],
    datas=datas,
    hiddenimports=['tkcalendar', 'babel.numbers', 'scipy._lib.array_api_compat', 'scipy._lib.array_api_compat.numpy', 'scipy._lib.array_api_compat.numpy.fft', 'scipy.sparse._sputils', 'scipy._lib._util', 'scipy._lib._array_api'],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='喵时纪程',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['application-note.ico'],
)
