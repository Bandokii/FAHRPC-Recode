# -*- mode: python ; coding: utf-8 -*-
# PyInstaller spec for the FAHRPC Windows installer.
# Build from the project root: uv run pyinstaller installer/fahrpc.spec
#
# Paths are relative to this spec file (installer/).

a = Analysis(
    ["../src/fahrpc/cli.py"],
    pathex=[],
    binaries=[],
    datas=[
        # Package assets (icons, logo) must travel with the bundle so that
        # importlib.resources.files("fahrpc") finds them at runtime.
        ("../src/fahrpc/assets", "fahrpc/assets"),
    ],
    hiddenimports=[
        # tray.py imports these conditionally inside try/except blocks;
        # PyInstaller misses them without explicit declaration.
        "pystray",
        "pystray._win32",
        "PIL",
        "PIL.Image",
        "PIL.ImageDraw",
        # telemetry.py imports psutil inside a try block.
        "psutil",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter", "_tkinter"],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="fahrpc",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    # UPX disabled: compression can trigger additional AV false-positive hits.
    upx=False,
    console=True,
    icon="../src/fahrpc/assets/icons/fahrpc.ico",
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,
    name="fahrpc",
)
