# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path
from PyInstaller.utils.hooks import collect_data_files, get_package_paths

qt_root = Path(get_package_paths('PySide6')[1])
runtime_binaries = [
    (str(qt_root / dll), '.') for dll in ('vcruntime140.dll', 'vcruntime140_1.dll')
    if (qt_root / dll).is_file()
]

datas = [('schema.sql', '.'), ('assets', 'assets')]
datas += collect_data_files('tzdata')


a = Analysis(
    ['main.py'],
    pathex=[],
    binaries=runtime_binaries,
    datas=datas,
    hiddenimports=[],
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
    name='LearnGraph',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['build/LearnGraph.ico'],
)
