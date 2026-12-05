# -*- mode: python ; coding: utf-8 -*-


a = Analysis(
    ['quickclip.py'],
    pathex=[],
    binaries=[],
    datas=[],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
# Windows provides the ICU shim used by this Qt build. Do not bundle
# unrelated ICU DLLs discovered on the build machine's PATH.
a.binaries = [entry for entry in a.binaries if entry[0].lower() not in {'icuuc.dll', 'icuin.dll', 'icu.dll'}]
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='QuickClip',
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
)

