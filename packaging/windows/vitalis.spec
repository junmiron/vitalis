# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for Vitalis Desktop (Standard Edition, Windows x64 --onedir)."""

from pathlib import Path

SPEC_DIR = Path(SPECPATH).resolve()
REPO_ROOT = SPEC_DIR.parents[1]

datas = [
    (str(REPO_ROOT / "data"), "data"),
    (str(REPO_ROOT / "configs"), "configs"),
    (str(REPO_ROOT / "examples" / "synthetic-exports"), "examples/synthetic-exports"),
    (str(REPO_ROOT / "apps" / "web" / "dist"), "apps/web/dist"),
    (str(REPO_ROOT / "src" / "vitalis" / "canonical" / "schema.sql"), "vitalis/canonical"),
]

for glb in sorted((REPO_ROOT / "apps" / "web" / "src" / "assets").glob("*.glb")):
    datas.append((str(glb), "apps/web/src/assets"))

hiddenimports = [
    "uvicorn",
    "uvicorn.logging",
    "uvicorn.loops",
    "uvicorn.loops.auto",
    "uvicorn.protocols",
    "uvicorn.protocols.http",
    "uvicorn.protocols.http.auto",
    "uvicorn.protocols.http.h11_impl",
    "uvicorn.protocols.websockets",
    "uvicorn.protocols.websockets.auto",
    "uvicorn.lifespan",
    "uvicorn.lifespan.on",
    "fastapi",
    "starlette",
    "starlette.middleware",
    "starlette.middleware.cors",
    "starlette.staticfiles",
    "starlette.responses",
    "pydantic",
    "pydantic_settings",
    "duckdb",
    "pandas",
    "numpy",
    "scipy._lib.messagestream",
    "scipy.optimize._trf",
    "scipy.special._cdflib",
    "scipy.linalg.cython_blas",
    "scipy.linalg.cython_lapack",
    "lxml.etree",
    "lxml._elementpath",
    "yaml",
    "httpx",
    "multipart",
    "python_multipart",
    "anyio._backends._asyncio",
    "fitz",
    "pymupdf",
]

excludes = [
    "torch",
    "torchvision",
    "torchaudio",
    "anny",
    "warp",
    "trimesh",
    "matplotlib",
    "tkinter",
    "pytest",
    "_pytest",
]

a = Analysis(
    [str(SPEC_DIR / "entry.py")],
    pathex=[str(REPO_ROOT / "src")],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Vitalis",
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
    icon=str(SPEC_DIR / "vitalis.ico"),
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="Vitalis",
)
