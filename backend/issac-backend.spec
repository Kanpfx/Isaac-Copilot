from pathlib import Path

from PyInstaller.utils.hooks import copy_metadata

source = Path(SPECPATH) / "src"
analysis = Analysis(
    [str(source / "issac_backend" / "__main__.py")],
    pathex=[str(source)],
    hookspath=[str(Path(SPECPATH) / "hooks")],
    datas=copy_metadata("issac-backend", recursive=True),
    hiddenimports=[
        "uvicorn.lifespan.on",
        "uvicorn.loops.asyncio",
        "uvicorn.protocols.http.h11_impl",
    ],
    # Jieba can read its dictionary directly without the packaging libraries.
    excludes=["pkg_resources", "setuptools"],
)
archive = PYZ(analysis.pure)
executable = EXE(
    archive,
    analysis.scripts,
    [],
    exclude_binaries=True,
    name="issac-backend",
    console=True,
    upx=False,
)
bundle = COLLECT(
    executable,
    analysis.binaries,
    analysis.datas,
    name="issac-backend",
    upx=False,
)
