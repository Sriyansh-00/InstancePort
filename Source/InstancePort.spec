# -*- mode: python ; coding: utf-8 -*-


import ssl
from pathlib import Path

# Keep the build runtime's additional trust policy when its SSL module uses one.
policy = Path(ssl.__file__).with_name("codex-rejected-cas.pem")
assets = [('src/snmigrate/ui/instanceport', 'snmigrate/ui/instanceport')]
if policy.exists():
    assets.append((str(policy), '.'))
elif policy.name in Path(ssl.__file__).read_text(encoding='utf-8'):
    raise FileNotFoundError(policy)

a = Analysis(
    ['launcher.py'],
    pathex=['src'],
    binaries=[],
    datas=assets,
    hiddenimports=['keyring.backends.Windows'],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['PIL', 'pytest', 'numpy', 'IPython', 'matplotlib', 'tkinter'],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='InstancePort',
    icon=str(Path("src/snmigrate/ui/instanceport/instanceport.ico").resolve()),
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
    name='InstancePort',
)
