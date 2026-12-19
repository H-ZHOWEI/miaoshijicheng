# -*- mode: python ; coding: utf-8 -*-
# 地基优化版：移除 scipy/sklearn/pandas 全量打包，体积从 680MB 降到数十 MB
datas = [('application-note.ico', '.')]

a = Analysis(
    ['reminder_app.py'],
    pathex=[],
    binaries=[],
    datas=datas,
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['pandas', 'numpy', 'scipy', 'sklearn', 'matplotlib', 'PIL'],
    noarchive=False,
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
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    icon=['application-note.ico'],
)
