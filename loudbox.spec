# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for Loudbox."""
from pathlib import Path

from PyInstaller.utils.hooks import collect_all

root = Path(SPECPATH).resolve()
soundfile_datas, soundfile_binaries, soundfile_hidden = collect_all("soundfile")

analysis = Analysis(
    [str(root / "packaging" / "loudbox_entry.py")],
    pathex=[str(root / "src")],
    binaries=soundfile_binaries,
    datas=[(str(root / "src" / "loudbox" / "web"), "loudbox/web"), *soundfile_datas],
    hiddenimports=[*soundfile_hidden, "tkinter", "tkinter.filedialog"],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)
pyz = PYZ(analysis.pure, analysis.zipped_data)
exe = EXE(
    pyz,
    analysis.scripts,
    [],
    exclude_binaries=True,
    name="Loudbox",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
coll = COLLECT(
    exe,
    analysis.binaries,
    analysis.zipfiles,
    analysis.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="Loudbox",
)
