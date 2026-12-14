import ctypes
import logging
import sys
from ctypes import wintypes
from io import BytesIO
from pathlib import PureWindowsPath
from wave import Error
from wave import open as open_wave

import httpx2
from fastapi import APIRouter, Request

from ..diagnostics import error_details

logger = logging.getLogger(__name__)

ASR_URL = "https://api.deepseek.com/v1/tools/asr"
MAX_WAV_SIZE = 44 + 16_000 * 2 * 30


def game_is_foreground() -> bool:
    if sys.platform != "win32":
        return False
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.GetWindowThreadProcessId.argtypes = (
        wintypes.HWND,
        ctypes.POINTER(wintypes.DWORD),
    )
    kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.QueryFullProcessImageNameW.argtypes = (
        wintypes.HANDLE,
        wintypes.DWORD,
        wintypes.LPWSTR,
        ctypes.POINTER(wintypes.DWORD),
    )
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(user32.GetForegroundWindow(), ctypes.byref(pid))
    handle = kernel32.OpenProcess(0x1000, False, pid)
    if not handle:
        return False
    try:
        name = ctypes.create_unicode_buffer(32768)
        size = wintypes.DWORD(len(name))
        return bool(
            kernel32.QueryFullProcessImageNameW(handle, 0, name, ctypes.byref(size))
        ) and (PureWindowsPath(name.value).name.casefold() == "isaac-ng.exe")
    finally:
        kernel32.CloseHandle(handle)


def voice_router(api_key: str) -> APIRouter:
    router = APIRouter()

    @router.get("/api/voice/game-focused")
    def game_focused() -> bool:
        return bool(api_key) and game_is_foreground()

    @router.post("/api/voice/transcribe")
    async def transcribe(request: Request) -> dict[str, str]:
        if not api_key:
            return {"error": "语音输入需要配置 DeepSeek 官方 API。"}
        audio = bytearray()
        async for chunk in request.stream():
            if len(audio) + len(chunk) > MAX_WAV_SIZE:
                return {"error": "录音最多支持 30 秒。"}
            audio.extend(chunk)
        try:
            with open_wave(BytesIO(audio)) as wav:
                if (
                    wav.getframerate() != 16_000
                    or wav.getsampwidth() != 2
                    or wav.getnchannels() != 1
                    or not 0 < wav.getnframes() <= 30 * 16_000
                    or len(wav.readframes(wav.getnframes())) != wav.getnframes() * 2
                ):
                    return {"error": "录音格式无效，请重试。"}
        except (EOFError, Error):
            return {"error": "录音格式无效，请重试。"}

        try:
            async with httpx2.AsyncClient(timeout=15, follow_redirects=False) as client:
                response = await client.post(
                    ASR_URL,
                    headers={"Authorization": f"Bearer {api_key}"},
                    files={"file": ("speech.wav", bytes(audio), "audio/wav")},
                )
            response.raise_for_status()
            result = response.json()
        except httpx2.HTTPStatusError as error:
            logger.warning("Voice transcription failed %s", error_details(error))
            if error.response.status_code in (401, 403):
                return {"error": "DeepSeek 转写鉴权失败，请检查 API Key。"}
            if error.response.status_code == 429:
                return {"error": "DeepSeek 转写请求过多，请稍后重试。"}
            return {"error": "DeepSeek 暂时无法转写，请稍后重试。"}
        except (httpx2.RequestError, ValueError) as error:
            logger.warning("Voice transcription failed %s", error_details(error))
            return {"error": "语音转写失败，请检查网络后重试。"}

        text = result.get("text") if isinstance(result, dict) else None
        return (
            {"text": text.strip()}
            if isinstance(text, str) and text.strip()
            else {"error": "没有识别到文字。"}
        )

    return router
