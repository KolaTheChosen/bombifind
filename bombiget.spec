# PyInstaller spec for BombiGet (optional).
# Build with: pyinstaller bombiget.spec
# Then run dist/bombiget/bombiget.exe (or run_app.py with PyInstaller boot).

import os
from PyInstaller.utils.hooks import collect_submodules

here = os.path.abspath(".")

a = None
pyz = None

# BombiGet's agent module imports many sibling modules; collect them.
hiddenimports = collect_submodules("bombiget_agent") if False else []
hiddenimports = ["ag_ui.core.events", "ag_ui.encoder"]

a = Analysis(
    ["run_app.py"],
    pathex=[here],
    binaries=[],
    datas=[(os.path.join(here, "ui.html"), "."), (os.path.join(here, "icon.png"), ".")],
    hiddenimports=hiddenimports,
    hookspath=[],
    runtime_hooks=[],
    excludes=[],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=None,
)
pyz = PYZ(a.pure, a.zipped_data, cipher=None)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    name="bombiget",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
)
