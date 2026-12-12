from pathlib import Path

from PyInstaller.utils.hooks import copy_metadata

name = "issac-backend"
source = Path(SPECPATH) / "src"
analysis = Analysis(
    [str(source / "issac_backend" / "__main__.py")],
    pathex=[str(source)],
    datas=copy_metadata(name, recursive=True),
    hiddenimports=[
        "uvicorn.lifespan.on",
        "uvicorn.loops.asyncio",
        "uvicorn.protocols.http.h11_impl",
    ],
    excludes=["setuptools"],
)
archive = PYZ(analysis.pure)
executable = EXE(
    archive,
    analysis.scripts,
    [],
    exclude_binaries=True,
    name=name,
    console=True,
    upx=False,
)
bundle = COLLECT(
    executable,
    analysis.binaries,
    [data for data in analysis.datas if Path(data[0]).name != "direct_url.json"],
    name=name,
    upx=False,
)
