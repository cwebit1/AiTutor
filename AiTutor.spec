# -*- mode: python ; coding: utf-8 -*-

# Spec univoco per costruire AiTutor.exe (locale e GitHub Actions).
# Un solo file, senza console. Punto d'ingresso: scripts/finestra.py
# (gestisce sia l'apertura della finestra sia --autotest).

block_cipher = None

a = Analysis(
    ["scripts/finestra.py"],
    pathex=["scripts"],
    binaries=[],
    datas=[],
    hiddenimports=["pymupdf4llm", "pymupdf"],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name="AiTutor",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,  # exe senza finestra di console
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    version="version.txt",
)
