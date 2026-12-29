"""TikTok draft upload protocol and validation of generated MP4 files."""

from __future__ import annotations

import asyncio
import json
import math
import subprocess
from fractions import Fraction
from pathlib import Path
from urllib.parse import urlsplit
from typing import Any

import httpx

DRAFT_INIT_URL = "https://open.tiktokapis.com/v2/post/publish/inbox/video/init/"
STATUS_URL = "https://open.tiktokapis.com/v2/post/publish/status/fetch/"
MIN_CHUNK_BYTES = 5 * 1024 * 1024
MAX_CHUNK_BYTES = 64 * 1024 * 1024
MAX_FINAL_CHUNK_BYTES = 128 * 1024 * 1024
MAX_VIDEO_BYTES = 4 * 1024 * 1024 * 1024
MAX_UPLOAD_SECONDS = 60 * 60


class ContentPostingError(RuntimeError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def chunk_plan(video_size: int) -> tuple[int, int]:
    """Return a legal fixed chunk size and total count per TikTok's current rules."""
    if video_size <= 0 or video_size > MAX_VIDEO_BYTES:
        raise ContentPostingError("INVALID_VIDEO_SIZE", "El video está vacío o supera 4 GB.")
    if video_size < MIN_CHUNK_BYTES:
        return video_size, 1
    count = math.ceil(video_size / MAX_CHUNK_BYTES)
    chunk_size = video_size // count
    count = video_size // chunk_size
    final_size = video_size - chunk_size * (count - 1)
    if not MIN_CHUNK_BYTES <= chunk_size <= MAX_CHUNK_BYTES:
        raise ContentPostingError("INVALID_CHUNK_PLAN", "No se pudo calcular una carga compatible.")
    if not MIN_CHUNK_BYTES <= final_size <= MAX_FINAL_CHUNK_BYTES:
        raise ContentPostingError("INVALID_CHUNK_PLAN", "No se pudo calcular una carga compatible.")
    return chunk_size, count


def validate_video(path: Path) -> dict[str, Any]:
    """Verify a generated MP4 with magic bytes and ffprobe against TikTok's limits."""
    if not path.is_file():
        raise ContentPostingError("VIDEO_MISSING", "El video generado ya no está disponible.")
    size = path.stat().st_size
    if size <= 0 or size > MAX_VIDEO_BYTES:
        raise ContentPostingError("INVALID_VIDEO_SIZE", "El video está vacío o supera 4 GB.")
    with path.open("rb") as video_file:
        header = video_file.read(16)
    if len(header) < 12 or header[4:8] != b"ftyp":
        raise ContentPostingError("INVALID_VIDEO_FORMAT", "El archivo generado no es un video MP4 válido.")
    try:
        result = subprocess.run(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "format=format_name,duration:stream=codec_type,codec_name,width,height,r_frame_rate",
                "-of",
                "json",
                str(path),
            ],
            check=True,
            capture_output=True,
            text=True,
            timeout=30,
        )
        metadata = json.loads(result.stdout)
        video_stream = next(
            stream for stream in metadata.get("streams", []) if stream.get("codec_type") == "video"
        )
        formats = str(metadata.get("format", {}).get("format_name", "")).split(",")
        codec = video_stream.get("codec_name")
        width = int(video_stream["width"])
        height = int(video_stream["height"])
        frame_rate = float(Fraction(video_stream["r_frame_rate"]))
        duration = float(metadata["format"]["duration"])
    except (OSError, subprocess.SubprocessError, StopIteration, KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
        raise ContentPostingError("INVALID_VIDEO", "No se pudo validar el video generado.") from exc

    if "mp4" not in formats and "mov" not in formats:
        raise ContentPostingError("INVALID_VIDEO_FORMAT", "TikTok requiere un contenedor MP4 o MOV.")
    if codec not in {"h264", "hevc", "vp8", "vp9"}:
        raise ContentPostingError("INVALID_VIDEO_CODEC", "El códec del video no es compatible con TikTok.")
    if not (360 <= width <= 4096 and 360 <= height <= 4096):
        raise ContentPostingError("INVALID_VIDEO_RESOLUTION", "La resolución no cumple los límites de TikTok.")
    if not (23 <= frame_rate <= 60):
        raise ContentPostingError("INVALID_VIDEO_FRAME_RATE", "La frecuencia de cuadros debe estar entre 23 y 60 FPS.")
    if not (0 < duration <= 600):
        raise ContentPostingError("INVALID_VIDEO_DURATION", "La duración supera el máximo documentado por TikTok.")
    chunk_plan(size)
    return {
        "size": size,
        "mime_type": "video/mp4" if "mp4" in formats else "video/quicktime",
        "duration": duration,
        "width": width,
        "height": height,
        "codec": codec,
        "frame_rate": frame_rate,
    }


async def download_editor_video(
    client: httpx.AsyncClient,
    editor_base_url: str,
    editor_api_key: str,
    editor_job_id: str,
    destination: Path,
) -> dict[str, Any]:
    headers = {"X-Observa1-Api-Key": editor_api_key} if editor_api_key else {}
    base_url = editor_base_url.rstrip("/")
    try:
        status_response = await client.get(
            f"{base_url}/api/jobs/{editor_job_id}", headers=headers, follow_redirects=False
        )
        if status_response.status_code == 404:
            raise ContentPostingError("EDITOR_JOB_NOT_FOUND", "No se encontró el trabajo en el generador.")
        status_response.raise_for_status()
        status = status_response.json()
        if not isinstance(status, dict) or status.get("job_id") != editor_job_id:
            raise ContentPostingError("EDITOR_RESPONSE_INVALID", "El generador devolvió un estado inválido.")
        if status.get("status") != "done" or not status.get("video_url"):
            raise ContentPostingError("VIDEO_NOT_READY", "El video aún no terminó de generarse.")
        size = 0
        async with client.stream(
            "GET",
            f"{base_url}/api/jobs/{editor_job_id}/video",
            headers=headers,
            follow_redirects=False,
        ) as video_response:
            video_response.raise_for_status()
            content_type = video_response.headers.get("content-type", "").split(";", 1)[0].lower()
            if content_type != "video/mp4":
                raise ContentPostingError("INVALID_VIDEO_MIME", "El generador no entregó un video MP4.")
            with destination.open("wb") as output:
                async for data in video_response.aiter_bytes(1024 * 1024):
                    size += len(data)
                    if size > MAX_VIDEO_BYTES:
                        raise ContentPostingError("INVALID_VIDEO_SIZE", "El video supera 4 GB.")
                    output.write(data)
        expected_size = status.get("video_size_bytes")
        if expected_size is not None and int(expected_size) != size:
            raise ContentPostingError("VIDEO_INTEGRITY_FAILED", "El tamaño descargado no coincide con el generador.")
        return status
    except ContentPostingError:
        raise
    except (httpx.HTTPError, ValueError, OSError) as exc:
        raise ContentPostingError("EDITOR_UNAVAILABLE", "No se pudo obtener el video del generador.") from exc


def _validate_upload_url(upload_url: Any) -> str:
    if not isinstance(upload_url, str) or len(upload_url) > 2048:
        raise ContentPostingError("TIKTOK_RESPONSE_INVALID", "TikTok no devolvió una URL de carga válida.")
    parsed = urlsplit(upload_url)
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or not (parsed.hostname == "tiktokapis.com" or parsed.hostname.endswith(".tiktokapis.com"))
        or parsed.username
        or parsed.password
        or parsed.port not in (None, 443)
    ):
        raise ContentPostingError("TIKTOK_RESPONSE_INVALID", "TikTok devolvió un destino de carga no permitido.")
    return upload_url


async def initialize_draft(
    client: httpx.AsyncClient,
    access_token: str,
    video_size: int,
) -> tuple[str, str]:
    chunk_size, total_chunk_count = chunk_plan(video_size)
    try:
        response = await client.post(
            DRAFT_INIT_URL,
            headers={
                "Authorization": f"Bearer {access_token}",
                "Content-Type": "application/json; charset=UTF-8",
            },
            json={
                "source_info": {
                    "source": "FILE_UPLOAD",
                    "video_size": video_size,
                    "chunk_size": chunk_size,
                    "total_chunk_count": total_chunk_count,
                }
            },
        )
        response.raise_for_status()
        result = response.json()
    except httpx.HTTPStatusError as exc:
        status_code = exc.response.status_code
        code = "access_token_invalid" if status_code == 401 else "RATE_LIMITED" if status_code == 429 else "TIKTOK_UNAVAILABLE"
        try:
            provider_error = exc.response.json().get("error", {})
            if isinstance(provider_error, dict) and provider_error.get("code"):
                code = str(provider_error["code"])
        except (ValueError, AttributeError):
            pass
        if code == "spam_risk_too_many_pending_share":
            message = "TikTok alcanzó el límite de borradores pendientes; publica o descarta uno desde TikTok."
        elif code == "scope_not_authorized":
            message = "La cuenta debe volver a autorizar el permiso video.upload."
        elif code == "rate_limit_exceeded" or status_code == 429:
            message = "TikTok limitó las solicitudes; intenta más tarde."
        else:
            message = "TikTok no pudo iniciar la carga del borrador."
        raise ContentPostingError(code, message) from exc
    except (httpx.HTTPError, ValueError) as exc:
        code = "TIKTOK_UNAVAILABLE"
        raise ContentPostingError(code, "TikTok no pudo iniciar la carga del borrador.") from exc
    if not isinstance(result, dict):
        raise ContentPostingError("TIKTOK_RESPONSE_INVALID", "TikTok devolvió una respuesta inválida.")
    error = result.get("error") or {}
    if not isinstance(error, dict) or error.get("code") != "ok":
        code = str(error.get("code", "TIKTOK_REJECTED")) if isinstance(error, dict) else "TIKTOK_REJECTED"
        if code == "spam_risk_too_many_pending_share":
            message = "TikTok alcanzó el límite de borradores pendientes; publica o descarta uno desde TikTok."
        elif code == "scope_not_authorized":
            message = "La cuenta debe volver a autorizar el permiso video.upload."
        elif code == "rate_limit_exceeded":
            message = "TikTok limitó las solicitudes; intenta más tarde."
        else:
            message = "TikTok rechazó la inicialización del borrador."
        raise ContentPostingError(code, message)
    data = result.get("data") or {}
    publish_id = data.get("publish_id") if isinstance(data, dict) else None
    upload_url = data.get("upload_url") if isinstance(data, dict) else None
    if not isinstance(publish_id, str) or not publish_id or len(publish_id) > 64:
        raise ContentPostingError("TIKTOK_RESPONSE_INVALID", "TikTok no devolvió un publish_id válido.")
    return publish_id, _validate_upload_url(upload_url)


async def transfer_file(
    client: httpx.AsyncClient,
    upload_url: str,
    path: Path,
    video_size: int,
    mime_type: str,
) -> None:
    chunk_size, count = chunk_plan(video_size)
    started = asyncio.get_running_loop().time()
    with path.open("rb") as video_file:
        for index in range(count):
            if asyncio.get_running_loop().time() - started > MAX_UPLOAD_SECONDS:
                raise ContentPostingError("UPLOAD_URL_EXPIRED", "La carga superó la hora de vigencia de TikTok.")
            first_byte = index * chunk_size
            current_chunk_size = video_size - first_byte if index == count - 1 else chunk_size
            data = await asyncio.to_thread(video_file.read, current_chunk_size)
            if not data:
                raise ContentPostingError("VIDEO_INTEGRITY_FAILED", "El video terminó antes del tamaño esperado.")
            last_byte = first_byte + len(data) - 1
            expected_status = 201 if index == count - 1 else 206
            try:
                response = await client.put(
                    upload_url,
                    headers={
                        "Content-Type": mime_type,
                        "Content-Length": str(len(data)),
                        "Content-Range": f"bytes {first_byte}-{last_byte}/{video_size}",
                    },
                    content=data,
                    follow_redirects=False,
                )
            except httpx.HTTPError as exc:
                raise ContentPostingError(
                    "TRANSFER_UNCERTAIN", "La transferencia se interrumpió; no se reintentó para evitar duplicados."
                ) from exc
            if 500 <= response.status_code <= 599:
                try:
                    response = await client.put(
                        upload_url,
                        headers={
                            "Content-Type": mime_type,
                            "Content-Length": str(len(data)),
                            "Content-Range": f"bytes {first_byte}-{last_byte}/{video_size}",
                        },
                        content=data,
                        follow_redirects=False,
                    )
                except httpx.HTTPError as exc:
                    raise ContentPostingError(
                        "TRANSFER_UNCERTAIN", "TikTok no confirmó el reintento del chunk."
                    ) from exc
            if response.status_code == 403:
                raise ContentPostingError("UPLOAD_URL_EXPIRED", "La URL temporal de carga expiró.")
            if response.status_code == 429:
                raise ContentPostingError("RATE_LIMITED", "TikTok limitó la transferencia; intenta más tarde.")
            if response.status_code != expected_status:
                raise ContentPostingError("TRANSFER_FAILED", "TikTok no confirmó el chunk del video.")
    if path.stat().st_size != video_size:
        raise ContentPostingError("VIDEO_INTEGRITY_FAILED", "El tamaño del video cambió durante la transferencia.")


async def fetch_status(client: httpx.AsyncClient, access_token: str, publish_id: str) -> dict[str, Any]:
    try:
        response = await client.post(
            STATUS_URL,
            headers={
                "Authorization": f"Bearer {access_token}",
                "Content-Type": "application/json; charset=UTF-8",
            },
            json={"publish_id": publish_id},
        )
        response.raise_for_status()
        result = response.json()
    except httpx.HTTPStatusError as exc:
        status_code = exc.response.status_code
        code = "access_token_invalid" if status_code == 401 else "RATE_LIMITED" if status_code == 429 else "TIKTOK_STATUS_UNAVAILABLE"
        try:
            provider_error = exc.response.json().get("error", {})
            if isinstance(provider_error, dict) and provider_error.get("code"):
                code = str(provider_error["code"])
        except (ValueError, AttributeError):
            pass
        raise ContentPostingError(code, "No se pudo consultar el estado del borrador en TikTok.") from exc
    except (httpx.HTTPError, ValueError) as exc:
        status_code = getattr(getattr(exc, "response", None), "status_code", None)
        code = "RATE_LIMITED" if status_code == 429 else "TIKTOK_STATUS_UNAVAILABLE"
        raise ContentPostingError(code, "No se pudo consultar el estado del borrador en TikTok.") from exc
    if not isinstance(result, dict):
        raise ContentPostingError("TIKTOK_RESPONSE_INVALID", "TikTok devolvió un estado inválido.")
    error = result.get("error") or {}
    data = result.get("data") or {}
    if not isinstance(error, dict) or error.get("code") != "ok" or not isinstance(data, dict):
        code = str(error.get("code", "TIKTOK_STATUS_FAILED")) if isinstance(error, dict) else "TIKTOK_STATUS_FAILED"
        raise ContentPostingError(code, "TikTok rechazó la consulta de estado.")
    if data.get("status") not in {
        "PROCESSING_UPLOAD",
        "PROCESSING_DOWNLOAD",
        "SEND_TO_USER_INBOX",
        "PUBLISH_COMPLETE",
        "FAILED",
    }:
        raise ContentPostingError("TIKTOK_RESPONSE_INVALID", "TikTok devolvió un estado desconocido.")
    return data
