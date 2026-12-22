# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for the TeleJoin Manager local backend.

Build from the repository root:

    backend\\.venv\\Scripts\\python.exe -m PyInstaller --noconfirm --clean `
        backend\\telejoin-backend.spec `
        --distpath backend\\build\\dist --workpath backend\\build\\work

Output: backend\\build\\dist\\telejoin-backend\\telejoin-backend.exe
(one-directory bundle; electron-builder copies it to resources\\backend).
"""

from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

backend_dir = Path(SPECPATH).resolve()
project_root = backend_dir.parent

# Alembic loads migration scripts from disk at runtime, so migrations must be
# real data files in the bundle (app.paths.get_migrations_dir() resolves them
# under sys._MEIPASS for a frozen build).
datas = [
    (str(backend_dir / "migrations"), "migrations"),
]
datas += collect_data_files("certifi")

hiddenimports = [
    "aiosqlite",
    "sqlalchemy.dialects.sqlite.aiosqlite",
    "uvicorn.logging",
    "uvicorn.loops.auto",
    "uvicorn.protocols.http.auto",
    "uvicorn.protocols.websockets.auto",
    "uvicorn.lifespan.on",
]
hiddenimports += collect_submodules("app")

a = Analysis(
    [str(backend_dir / "run_backend.py")],
    pathex=[str(backend_dir)],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["pytest", "tkinter"],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="telejoin-backend",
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
    icon=str(project_root / "installer" / "icons" / "app.ico"),
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="telejoin-backend",
)
