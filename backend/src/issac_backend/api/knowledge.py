import asyncio
import logging
from hashlib import sha256
from pathlib import Path
from shutil import copyfile, copyfileobj, rmtree
from time import monotonic
from typing import Annotated
from uuid import uuid4
from zipfile import BadZipFile, ZipFile
from zlib import error as CompressionError

import httpx2
from fastapi import APIRouter
from pydantic import BaseModel, Field, StringConstraints
from starlette.concurrency import run_in_threadpool

from ..diagnostics import error_details
from ..knowledge.database import KnowledgeStatus, knowledge_status

logger = logging.getLogger(__name__)

REPOSITORY = "Kanpfx/Isaac-Copilot"
ARCHIVE_NAME = "knowledge.zip"
DATABASE_NAME = "knowledge.db"
LICENSE_NAME = "DATA.txt"
MAX_ARCHIVE_BYTES = 64 * 1024 * 1024
ARCHIVE_FILES = {DATABASE_NAME: 128 * 1024 * 1024, LICENSE_NAME: 64 * 1024}

Digest = Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")]


class ReleaseAsset(BaseModel):
    size: Annotated[int, Field(strict=True, gt=0, le=MAX_ARCHIVE_BYTES)]
    digest: Annotated[str, StringConstraints(pattern=r"^sha256:[a-f0-9]{64}$")]


class InstallKnowledge(BaseModel):
    revision: Digest


async def _https_only(request: httpx2.Request) -> None:
    if request.url.scheme != "https" or request.url.userinfo:
        raise ValueError("The release source must use HTTPS without credentials.")


def _client() -> httpx2.AsyncClient:
    return httpx2.AsyncClient(
        timeout=20,
        follow_redirects=True,
        max_redirects=5,
        event_hooks={"request": [_https_only]},
    )


async def _release_asset(client: httpx2.AsyncClient, tag: str) -> ReleaseAsset | None:
    started = monotonic()
    response = await client.get(
        f"https://api.github.com/repos/{REPOSITORY}/releases/tags/{tag}"
    )
    if response.status_code == 404:
        logger.warning("Knowledge release unavailable tag=%s http_status=404", tag)
        return None
    response.raise_for_status()
    release = response.json()
    assets = release.get("assets") if isinstance(release, dict) else None
    if not isinstance(assets, list):
        raise TypeError("Invalid GitHub release metadata.")
    for asset in assets:
        if (
            isinstance(asset, dict)
            and asset.get("name") == ARCHIVE_NAME
            and asset.get("state") == "uploaded"
        ):
            result = ReleaseAsset.model_validate(asset)
            logger.info(
                "Knowledge release tag=%s bytes=%d elapsed_ms=%d",
                tag,
                result.size,
                (monotonic() - started) * 1000,
            )
            return result
    logger.warning("Knowledge release missing asset tag=%s", tag)
    return None


def _extract_and_install(directory: Path, destination: Path) -> None:
    with ZipFile(directory / ARCHIVE_NAME) as archive:
        entries = archive.infolist()
        if (
            len(entries) != len(ARCHIVE_FILES)
            or {entry.filename for entry in entries} != ARCHIVE_FILES.keys()
        ):
            raise ValueError("Expected the database and license at the ZIP root.")
        for entry in entries:
            if (
                entry.flag_bits & 1
                or not 0 < entry.file_size <= ARCHIVE_FILES[entry.filename]
            ):
                raise ValueError("Invalid knowledge archive entry.")
            with (
                archive.open(entry) as source,
                (directory / entry.filename).open("wb") as output,
            ):
                copyfileobj(source, output)

    candidate = directory / DATABASE_NAME
    status = knowledge_status(candidate)
    logger.info("Knowledge archive extracted database_status=%s", status)
    if status != "ready":
        raise ValueError("Knowledge database failed SQLite validation.")
    license_path = destination.with_name(LICENSE_NAME)
    previous_license = directory / "previous-license"
    if license_path.exists():
        copyfile(license_path, previous_license)
    (directory / LICENSE_NAME).replace(license_path)
    try:
        candidate.replace(destination)
    except OSError:
        if previous_license.exists():
            previous_license.replace(license_path)
        else:
            license_path.unlink()
        raise


async def _install_release(
    client: httpx2.AsyncClient, tag: str, asset: ReleaseAsset, destination: Path
) -> None:
    # The installed files keep their staging ACL when moved on Windows.
    directory = destination.with_name(f".knowledge-{uuid4().hex}")
    directory.mkdir(parents=True)
    try:
        started = monotonic()
        digest = sha256()
        size = 0
        url = f"https://github.com/{REPOSITORY}/releases/download/{tag}/{ARCHIVE_NAME}"
        async with asyncio.timeout(95), client.stream("GET", url) as response:
            response.raise_for_status()
            with (directory / ARCHIVE_NAME).open("wb") as output:
                async for chunk in response.aiter_bytes(chunk_size=128 * 1024):
                    size += len(chunk)
                    if size > asset.size:
                        raise ValueError(
                            "Knowledge archive exceeds the advertised size."
                        )
                    digest.update(chunk)
                    output.write(chunk)
        logger.info(
            "Knowledge download bytes=%d elapsed_ms=%d",
            size,
            (monotonic() - started) * 1000,
        )
        if size != asset.size or f"sha256:{digest.hexdigest()}" != asset.digest:
            raise ValueError("Knowledge archive failed size or SHA-256 verification.")
        logger.info("Knowledge checksum verified")
        await run_in_threadpool(_extract_and_install, directory, destination)
    finally:
        rmtree(directory)


def knowledge_router(
    destination: Path | None, status: KnowledgeStatus, version: str
) -> APIRouter:
    router = APIRouter(prefix="/api/knowledge")
    tag = f"v{version}"
    install_lock = asyncio.Lock()
    unavailable = "当前应用版本暂无可下载的数据库。"

    @router.get("")
    def get_knowledge() -> dict:
        return {"status": status, "downloadAvailable": destination is not None}

    @router.get("/release")
    async def get_release() -> dict:
        if destination is None:
            return {"ok": False, "message": unavailable}
        try:
            async with asyncio.timeout(25), _client() as client:
                asset = await _release_asset(client, tag)
        except (TimeoutError, httpx2.HTTPError, TypeError, ValueError) as error:
            logger.warning(
                "Knowledge release query failed tag=%s %s", tag, error_details(error)
            )
            return {"ok": False, "message": "无法读取数据库发布信息，请重试。"}
        if asset is None:
            return {"ok": False, "message": unavailable}
        return {
            "ok": True,
            "version": tag,
            "size": asset.size,
            "licenseUrl": f"https://github.com/{REPOSITORY}/blob/{tag}/data/knowledge/{LICENSE_NAME}",
            "revision": asset.digest.removeprefix("sha256:"),
        }

    @router.post("/install")
    async def install(request: InstallKnowledge) -> dict:
        if destination is None:
            return {"ok": False, "message": unavailable}
        if install_lock.locked():
            return {"ok": False, "message": "数据库正在下载。"}
        async with install_lock:
            stage = "release"
            try:
                async with _client() as client:
                    async with asyncio.timeout(20):
                        asset = await _release_asset(client, tag)
                    if asset is None:
                        return {"ok": False, "message": unavailable}
                    if asset.digest != f"sha256:{request.revision}":
                        logger.warning("Knowledge release changed tag=%s", tag)
                        return {
                            "ok": False,
                            "message": "数据库发布文件已变更，请重新查看许可并确认。",
                        }
                    stage = "download"
                    await _install_release(client, tag, asset, destination)
            except (TimeoutError, httpx2.HTTPError) as error:
                logger.warning(
                    "Knowledge install failed stage=%s %s", stage, error_details(error)
                )
                return {"ok": False, "message": "数据库下载中断，请重试。"}
            except (
                ValueError,
                TypeError,
                BadZipFile,
                EOFError,
                NotImplementedError,
                CompressionError,
            ) as error:
                logger.warning("Knowledge validation failed %s", error_details(error))
                return {
                    "ok": False,
                    "message": "数据库压缩包、文件校验或版本检查未通过。",
                }
            except OSError as error:
                logger.error("Knowledge file operation failed %s", error_details(error))
                return {
                    "ok": False,
                    "message": "无法写入本机数据库，请关闭正在使用它的程序后重试。",
                }
        logger.info("Knowledge installed tag=%s", tag)
        return {"ok": True, "version": tag}

    return router
