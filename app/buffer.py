"""Puente autenticado de la editora de UI al servicio de Buffer en el Publisher.

Expone rutas bajo ``/api/buffer/*`` para que la interfaz del generador pueda:
- Consultar el estado de conexi\u00f3n con Buffer.
- Listar canales disponibles (TikTok y otras redes).
- Crear y programar publicaciones de video.
- Consultar el estado de las publicaciones.
- Consultar el historial de publicaciones.

Nunca expone ``BUFFER_API_KEY`` ni tokens al frontend. Toda la comunicaci\u00f3n
con el Publisher va autenticada con ``PUBLISHER_API_KEY``.
"""

from __future__ import annotations

import asyncio
import uuid
from pathlib import Path
from typing import Any

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from app import jobs
from app.config import get_settings

router = APIRouter(prefix="/api/buffer", tags=["Buffer"])
PUBLISHER_TIMEOUT = httpx.Timeout(30, connect=5)


class BufferConfigStatus(BaseModel):
    configured: bool
    connected: bool
    provider: str = "buffer"
    error: str | None = None
    message: str | None = None


class ChannelSummary(BaseModel):
    channel_id: str
    platform: str
    handle: str | None = None
    name: str | None = None
    can_publish: bool = False


class CreatePublicationRequest(BaseModel):
    job_id: str = Field(min_length=36, max_length=36)
    channel_id: str = Field(min_length=1)
    text: str = Field(max_length=2200)
    method: str = Field(default="automatic")
    scheduled_at: str | None = None


class PublicationSummary(BaseModel):
    publication_id: str
    channel_id: str
    media_id: str
    status: str
    method: str
    scheduled_at: str | None = None
    error: str | None = None
    created_at: str | None = None
    updated_at: str | None = None
    message: str | None = None


def _publisher_config() -> tuple[str, str]:
    settings = get_settings()
    base_url = settings.publisher_base_url.rstrip("/")
    api_key = settings.publisher_api_key
    if not base_url or not api_key:
        raise HTTPException(
            status_code=503,
            detail="El servicio Publisher no est\u00e1 configurado.",
        )
    return base_url, api_key


async def publisher_json(
    method: str,
    path: str,
    *,
    json: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Llama al Publisher usando PUBLISHER_API_KEY (solo backend)."""
    base_url, api_key = _publisher_config()
    try:
        async with httpx.AsyncClient(timeout=PUBLISHER_TIMEOUT) as client:
            response = await client.request(
                method,
                f"{base_url}{path}",
                headers={"X-Publisher-Api-Key": api_key},
                json=json,
            )
    except httpx.RequestError as exc:
        raise HTTPException(
            status_code=503,
            detail="No se pudo comunicar con el Publisher.",
        ) from exc
    if response.is_error:
        status_code = (
            response.status_code
            if response.status_code in {400, 401, 403, 404, 409, 422, 429, 503}
            else 502
        )
        detail = {
            400: "El Publisher rechaz\u00f3 la solicitud o el video.",
            401: "La comunicaci\u00f3n interna con Publisher necesita revisi\u00f3n.",
            403: "La cuenta o el canal no tiene el permiso necesario.",
            404: "No se encontr\u00f3 el recurso solicitado.",
            409: "La operaci\u00f3n ya existe o no est\u00e1 lista.",
            422: "Los datos enviados no son v\u00e1lidos.",
            429: "L\u00edmite temporal de solicitudes alcanzado.",
            503: "El Publisher no est\u00e1 disponible.",
        }.get(status_code, "El Publisher no pudo completar la operaci\u00f3n.")
        raise HTTPException(status_code=status_code, detail=detail)
    try:
        return response.json()
    except ValueError as exc:
        raise HTTPException(
            status_code=502,
            detail="El Publisher devolvi\u00f3 una respuesta no v\u00e1lida.",
        ) from exc


def _public_publication(job: dict[str, Any]) -> PublicationSummary:
    return PublicationSummary(
        publication_id=job.get("publication_id", ""),
        channel_id=job.get("channel_id", ""),
        media_id=job.get("media_id", ""),
        status=job.get("status", "draft"),
        method=job.get("method", "automatic"),
        scheduled_at=job.get("scheduled_at"),
        error=job.get("error"),
        created_at=job.get("created_at"),
        updated_at=job.get("updated_at"),
        message=job.get("message"),
    )


@router.get("/status", response_model=BufferConfigStatus)
async def buffer_status() -> BufferConfigStatus:
    """Estado de configuración y conexión con Buffer."""
    settings = get_settings()
    configured = bool(settings.publisher_base_url and settings.publisher_api_key)
    if not configured:
        return BufferConfigStatus(
            configured=False,
            connected=False,
            message="El servicio Publisher no está configurado en el servidor.",
        )
    try:
        result = await publisher_json("GET", "/buffer/verify")
        return BufferConfigStatus(
            configured=True,
            connected=bool(result.get("connected")),
            error=result.get("error"),
            message=result.get("message"),
        )
    except HTTPException as exc:
        return BufferConfigStatus(
            configured=True,
            connected=False,
            error=str(exc.detail or "No se pudo verificar la conexión con el Publisher."),
        )


@router.get("/channels", response_model=list[ChannelSummary])
async def buffer_channels() -> list[ChannelSummary]:
    """Lista canales disponibles en Buffer (TikTok y otras redes)."""
    result = await publisher_json("GET", "/buffer/channels")
    channels = result.get("channels", [])
    return [
        ChannelSummary(
            channel_id=c.get("channel_id", ""),
            platform=c.get("platform", "unknown"),
            handle=c.get("handle"),
            name=c.get("name"),
            can_publish=bool(c.get("can_publish", False)),
        )
        for c in channels
    ]


@router.get("/videos", response_model=dict[str, Any])
async def completed_videos(limit: int = Query(default=30, ge=1, le=100)):
    """Lista videos generados y listos para publicar."""
    root = Path(jobs.JOBS_DIR).resolve()
    videos: list[dict[str, Any]] = []
    try:
        candidates = sorted(root.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True)
    except (FileNotFoundError, OSError):
        return {"videos": []}
    for directory in candidates:
        try:
            resolved_directory = directory.resolve()
        except OSError:
            continue
        if not directory.is_dir() or not resolved_directory.is_relative_to(root):
            continue
        try:
            status = jobs.read_status(directory.name)
            if status.get("status") != "done" or not status.get("video"):
                continue
            if status.get("id") != directory.name:
                continue
            video_path = (resolved_directory / Path(str(status["video"])).name).resolve()
            if not video_path.is_relative_to(resolved_directory) or not video_path.is_file():
                continue
            videos.append(
                {
                    "job_id": status["id"],
                    "title": str(status.get("fields", {}).get("titulo") or "Video inmobiliario")[:120],
                    "location": str(status.get("fields", {}).get("ubicacion") or "")[:120],
                    "created_at": status.get("created_at"),
                    "updated_at": status.get("updated_at"),
                    "video_url": f"/api/jobs/{status['id']}/video",
                    "video_size_bytes": video_path.stat().st_size,
                }
            )
        except (FileNotFoundError, OSError, ValueError):
            continue
        if len(videos) >= limit:
            break
    return {"videos": videos}


@router.post("/publications", status_code=202, response_model=PublicationSummary)
async def create_publication(payload: CreatePublicationRequest) -> PublicationSummary:
    """Crea una publicaci\u00f3n en Buffer a partir de un video generado."""
    try:
        parsed = uuid.UUID(payload.job_id, version=4)
    except ValueError as exc:
        raise HTTPException(
            status_code=422,
            detail="El video seleccionado no es v\u00e1lido.",
        ) from exc
    if str(parsed) != payload.job_id:
        raise HTTPException(
            status_code=422,
            detail="El video seleccionado no es v\u00e1lido.",
        )
    try:
        status = jobs.read_status(payload.job_id)
    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=404,
            detail="No se encontr\u00f3 el video seleccionado.",
        ) from exc
    if status.get("status") != "done" or not status.get("video"):
        raise HTTPException(
            status_code=409,
            detail="El video todav\u00eda no termin\u00f3 de generarse.",
        )
    video_path = (jobs.job_dir(payload.job_id) / Path(str(status["video"])).name).resolve()
    if not video_path.is_relative_to(jobs.job_dir(payload.job_id).resolve()) or not video_path.is_file():
        raise HTTPException(
            status_code=404,
            detail="El archivo de video ya no est\u00e1 disponible.",
        )
    result = await publisher_json(
        "POST",
        "/buffer/publications",
        json={
            "channel_id": payload.channel_id,
            "local_job_id": payload.job_id,
            "local_video_path": str(video_path),
            "video_size_bytes": video_path.stat().st_size,
            "video_mime_type": "video/mp4",
            "text": payload.text,
            "method": payload.method,
            "scheduled_at": payload.scheduled_at,
        },
    )
    return _public_publication(result)


@router.get("/publications", response_model=list[PublicationSummary])
async def list_publications() -> list[PublicationSummary]:
    """Lista el historial de publicaciones de Buffer."""
    result = await publisher_json("GET", "/buffer/publications?limit=50")
    return [_public_publication(j) for j in result.get("publications", [])]


@router.get("/publications/{publication_id}", response_model=PublicationSummary)
async def get_publication(publication_id: str) -> PublicationSummary:
    """Consulta el estado de una publicaci\u00f3n."""
    try:
        uuid.UUID(publication_id, version=4)
    except ValueError as exc:
        raise HTTPException(
            status_code=404,
            detail="No se encontr\u00f3 la publicaci\u00f3n.",
        ) from exc
    result = await publisher_json("GET", f"/buffer/publications/{publication_id}")
    return _public_publication(result)
