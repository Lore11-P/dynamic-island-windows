# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller one-folder build for Dynamic Island.

Build from the repo root:  .\\packaging\\build.ps1
Output:                    dist\\DynamicIsland\\DynamicIsland.exe

dynamic_island/__main__.py uses a relative import, which cannot run as a
PyInstaller top-level script, so a tiny absolute-import launcher is generated.
"""
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files

ROOT = Path(SPECPATH).resolve().parent
ENTRY = ROOT / "build" / "pyinstaller_entry.py"
ENTRY.parent.mkdir(parents=True, exist_ok=True)
ENTRY.write_text("from dynamic_island.app import main\n\nmain()\n", encoding="utf-8")

DATA = (
    (ROOT / "dynamic_island" / "assets", "dynamic_island/assets"),
    (ROOT / "extension", "extension"),
    (ROOT / "scripts", "scripts"),
    (ROOT / "LICENSE", "."),
    (ROOT / "README.md", "."),
)
datas = [(str(src), dest) for src, dest in DATA if src.exists()]
datas += collect_data_files("tzdata")

ICON = ROOT / "packaging" / "icon.ico"

a = Analysis(
    [str(ENTRY)],
    pathex=[str(ROOT)],
    binaries=[],
    datas=datas,
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="DynamicIsland",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(ICON) if ICON.exists() else None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="DynamicIsland",
)
