# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller build definition for the portable Inkfont application."""

import os

from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs

project = os.path.abspath(SPECPATH)

datas = [
    (os.path.join(project, "fontcore.py"), "."),
    (os.path.join(project, "web"), "web"),
    (os.path.join(project, "vendor"), "vendor"),
    (os.path.join(project, "assets"), "assets"),
]
binaries = []
hiddenimports = [
    "clr", "pythonnet", "clr_loader",
    "webview",
    "webview.platforms.edgechromium",
    "webview.platforms.winforms",
]

# pywebview's guilib imports every backend lazily.  Excluding the non-Windows
# ones keeps Qt (500+ MB) out of the portable build.
excludes = [
    "PySide6", "PyQt5", "PyQt6", "qtpy", "shiboken6",
    "gi", "cefpython3", "win32com",
    "webview.platforms.qt",
    "webview.platforms.gtk",
    "webview.platforms.cocoa",
    "webview.platforms.cef",
    "webview.platforms.android",
    "webview.platforms.mshtml",
]

# Only Windows/WebView2 platform files; avoid pulling Qt/GTK/Cocoa backends.
datas += collect_data_files("webview", subdir="lib")
binaries += collect_dynamic_libs("webview")

# pythonnet's .NET runtime needs Python.Runtime.deps.json next to the DLL;
# PyInstaller's hook collects the DLL but not the deps manifest.
try:
    import pythonnet

    pn_runtime = os.path.join(os.path.dirname(pythonnet.__file__), "runtime")
    for extra in ("Python.Runtime.deps.json", "Python.Runtime.xml"):
        candidate = os.path.join(pn_runtime, extra)
        if os.path.isfile(candidate):
            datas.append((candidate, "pythonnet/runtime"))
except Exception:
    pass

a = Analysis(
    [os.path.join(project, "app.py")],
    pathex=[project],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Inkfont",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=True,
    icon=os.path.join(project, "assets", "app.ico"),
    version=os.path.join(project, "assets", "version_info.txt"),
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="Inkfont",
)
