# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_all

datas = [('E:/破甲软件/POJIA-Studio/web', 'web'), ('E:/破甲软件/POJIA-Studio/assets', 'assets'), ('E:/破甲软件/pojia-next/破甲一键通.py', 'engine'), ('E:/破甲软件/pojia-next/persona.md', 'engine'), ('E:/破甲软件/POJIA-Studio/runtime', 'runtime')]
binaries = []
hiddenimports = ['bottle', 'PIL.ImageGrab', 'clr', 'pefile', 'requests', 'capstone']
tmp_ret = collect_all('webview')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]
tmp_ret = collect_all('clr_loader')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]


a = Analysis(
    ['E:/破甲软件/POJIA-Studio/app.py'],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['tkinter'],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='XiaoYang-PoJia',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='XiaoYang-PoJia',
)
