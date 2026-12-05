# -*- mode: python ; coding: utf-8 -*-
"""视频下载器 PyInstaller 打包配置（one-folder，无控制台窗口）。

构建：
    pyinstaller --noconfirm --clean VideoDownloader.spec
"""
from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules

PROJECT = Path(SPECPATH).resolve()

a = Analysis(
    [str(PROJECT / "video_downloader.pyw")],
    pathex=[str(PROJECT)],
    binaries=[],
    datas=[],
    hiddenimports=collect_submodules("yt_dlp"),
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["matplotlib", "pandas", "scipy", "notebook", "jupyter"],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="VideoDownloader",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    icon=str(PROJECT / "assets" / "VideoDownloader.ico"),
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="VideoDownloader",
)
