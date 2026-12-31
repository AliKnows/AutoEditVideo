"""Authenticated same-origin bridge from the editor UI to the TikTok Publisher."""

from __future__ import annotations

import asyncio
import base64
import binascii
import hashlib
import hmac
import os
import secrets
import time
import uuid
from pathlib import Path
from typing import Any
from urllib.parse import urlencode, urlparse

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field

from app import jobs
from app.config import get_settings

router = APIRouter(prefix="/api/tiktok", tags=["TikTok"])
SESSION_COOKIE = "publisher_ui_session"
SESSION_TTL_SECONDS = 8 * 60 * 60
MIN_UI_PASSWORD_LENGTH = 6
PUBLISHER_TIMEOUT = httpx.Timeout(20, connect=5)
LOGIN_FAILURES: dict[str, tuple[int, float]] = {}


class LoginRequest(BaseModel):
    password: str


class DraftRequest(BaseModel):
    job_id: str = Field(min_length=36, max_length=36)
    open_id: str | None = Field(default=None, min_length=1, max_length=256)
    description: str | None = Field(default=None, max_length=2200)


class DirectRequest(BaseModel):
    job_id: str = Field(min_length=36, max_length=36)
    open_id: str | None = Field(default=None, min_length=1, max_length=256)
    title: str = Field(min_length=1, max_length=2200)
    privacy_level: str = Field(min_length=1, max_length=64)
    disable_comment: bool = False
    disable_duet: bool = False
    disable_stitch: bool = False


def _configured_session() -> tuple[str, str]:
    settings = get_settings()
    password = settings.publisher_ui_password
    secret = settings.publisher_ui_session_secret
    if len(password) < MIN_UI_PASSWORD_LENGTH or len(secret) < 32:
        raise HTTPException(
            status_code=503,
            detail="El acceso administrativo de TikTok no está configurado.",
        )
    return password, secret


def _publisher_config() -> tuple[str, str]:
    settings = get_settings()
    base_url = settings.publisher_base_url.rstrip("/")
    api_key = settings.publisher_api_key
    if not base_url or not api_key:
        raise HTTPException(status_code=503, detail="El servicio Publisher no está configurado.")
    parsed = urlparse(base_url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise HTTPException(status_code=503, detail="La dirección interna del Publisher no es válida.")
    if parsed.path not in ("", "/") or parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise HTTPException(status_code=503, detail="La dirección interna del Publisher no es válida.")
    return base_url, api_key


def _session_cookie_value(secret: str, expires_at: int) -> str:
    payload = f"{expires_at}:{secrets.token_urlsafe(18)}".encode()
    signature = hmac.new(secret.encode(), payload, hashlib.sha256).digest()
    encode = lambda value: base64.urlsafe_b64encode(value).decode().rstrip("=")
    return f"{encode(payload)}.{encode(signature)}"


def is_ui_session_valid(request: Request) -> bool:
    secret = get_settings().publisher_ui_session_secret
    if len(secret) < 32:
        return False
    token = request.cookies.get(SESSION_COOKIE, "")
    try:
        encoded_payload, encoded_signature = token.split(".", 1)
        decode = lambda value: base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
        payload = decode(encoded_payload)
        signature = decode(encoded_signature)
        expected = hmac.new(secret.encode(), payload, hashlib.sha256).digest()
        expires_at = int(payload.split(b":", 1)[0])
    except (ValueError, TypeError, binascii.Error):
        return False
    return expires_at >= int(time.time()) and hmac.compare_digest(signature, expected)


def require_ui_session(request: Request) -> None:
    if not is_ui_session_valid(request):
        raise HTTPException(status_code=401, detail="Inicia sesión para administrar TikTok.")


def _cookie_secure() -> bool:
    if "PUBLISHER_UI_COOKIE_SECURE" in os.environ:
        return os.environ["PUBLISHER_UI_COOKIE_SECURE"].strip().lower() == "true"
    return get_settings().environment == "production"


def _login_rate_limited(client_id: str, now: float) -> bool:
    count, started_at = LOGIN_FAILURES.get(client_id, (0, now))
    if now - started_at >= 300:
        LOGIN_FAILURES.pop(client_id, None)
        return False
    return count >= 5


def _record_login_failure(client_id: str, now: float) -> None:
    count, started_at = LOGIN_FAILURES.get(client_id, (0, now))
    if now - started_at >= 300:
        count, started_at = 0, now
    LOGIN_FAILURES[client_id] = (count + 1, started_at)


@router.get("/session")
def session_status(request: Request) -> dict[str, bool]:
    settings = get_settings()
    configured = bool(
        len(settings.publisher_ui_password) >= MIN_UI_PASSWORD_LENGTH
        and len(settings.publisher_ui_session_secret) >= 32
    )
    publisher_configured = bool(settings.publisher_base_url and settings.publisher_api_key)
    return {
        "configured": configured,
        "publisher_configured": publisher_configured,
        "authenticated": configured and is_ui_session_valid(request),
    }


@router.post("/session")
def create_session(payload: LoginRequest, request: Request, response: Response) -> dict[str, bool]:
    expected_password, secret = _configured_session()
    client_id = request.client.host if request.client else "unknown"
    now = time.monotonic()
    if _login_rate_limited(client_id, now):
        raise HTTPException(status_code=429, detail="Demasiados intentos. Espera unos minutos e inténtalo otra vez.")
    if not hmac.compare_digest(payload.password.encode(), expected_password.encode()):
        _record_login_failure(client_id, now)
        raise HTTPException(status_code=401, detail="La contraseña administrativa no es válida.")
    LOGIN_FAILURES.pop(client_id, None)
    expires_at = int(time.time()) + SESSION_TTL_SECONDS
    response.set_cookie(
        SESSION_COOKIE,
        _session_cookie_value(secret, expires_at),
        max_age=SESSION_TTL_SECONDS,
        httponly=True,
        secure=_cookie_secure(),
        samesite="strict",
        path="/",
    )
    return {"configured": True, "authenticated": True}


@router.delete("/session")
def delete_session(response: Response) -> dict[str, bool]:
    response.delete_cookie(SESSION_COOKIE, path="/", httponly=True, secure=_cookie_secure(), samesite="strict")
    return {"authenticated": False}


async def publisher_json(method: str, path: str, *, json: dict[str, Any] | None = None) -> dict[str, Any]:
    base_url, api_key = _publisher_config()
    try:
        async with httpx.AsyncClient(timeout=PUBLISHER_TIMEOUT, follow_redirects=False) as client:
            response = await client.request(
                method,
                f"{base_url}{path}",
                headers={"X-Publisher-Api-Key": api_key},
                json=json,
            )
    except httpx.RequestError as exc:
        raise HTTPException(status_code=503, detail="No se pudo comunicar con el Publisher.") from exc
    if response.is_error:
        status_code = response.status_code if response.status_code in {400, 401, 403, 404, 409, 422, 429, 503} else 502
        details = {
            400: "El Publisher rechazó la solicitud o el video.",
            401: "La comunicación interna con Publisher necesita revisión administrativa.",
            403: "La cuenta TikTok no tiene el permiso necesario.",
            404: "No se encontró el recurso solicitado.",
            409: "La cuenta o el trabajo no está listo para esta operación.",
            422: "Los datos enviados no son válidos.",
            429: "Se alcanzó un límite temporal de solicitudes o borradores.",
            503: "El Publisher no está disponible o necesita configuración.",
        }
        provider_detail = None
        if status_code in {400, 403, 404, 409, 422, 429}:
            try:
                payload = response.json()
                candidate = payload.get("detail") if isinstance(payload, dict) else None
                if isinstance(candidate, str) and 0 < len(candidate.strip()) <= 300:
                    provider_detail = candidate.strip()
            except ValueError:
                provider_detail = None
        detail = provider_detail or details.get(status_code, "El Publisher no pudo completar la operación.")
        raise HTTPException(status_code=status_code, detail=detail)
    try:
        result = response.json()
    except ValueError as exc:
        raise HTTPException(status_code=502, detail="El Publisher devolvió una respuesta no válida.") from exc
    if not isinstance(result, dict):
        raise HTTPException(status_code=502, detail="El Publisher devolvió una respuesta no válida.")
    return result


async def publisher_authorization_url() -> str:
    base_url, api_key = _publisher_config()
    try:
        async with httpx.AsyncClient(timeout=PUBLISHER_TIMEOUT, follow_redirects=False) as client:
            response = await client.get(
                f"{base_url}/tiktok/connect",
                headers={"X-Publisher-Api-Key": api_key},
            )
    except httpx.RequestError as exc:
        raise HTTPException(status_code=503, detail="No se pudo iniciar la conexión con TikTok.") from exc
    return response.headers.get("location", "") if response.status_code == 302 else ""


@router.get("/connect", dependencies=[Depends(require_ui_session)])
async def connect_tiktok() -> RedirectResponse:
    location = await publisher_authorization_url()
    parsed = urlparse(location)
    if parsed.scheme != "https" or parsed.hostname != "www.tiktok.com" or parsed.path != "/v2/auth/authorize/":
        raise HTTPException(status_code=502, detail="El Publisher devolvió una dirección OAuth no válida.")
    return RedirectResponse(location, status_code=302)


@router.get("/status", dependencies=[Depends(require_ui_session)])
async def tiktok_status() -> dict[str, Any]:
    accounts, uploads = await asyncio.gather(
        publisher_json("GET", "/tiktok/accounts"),
        publisher_json("GET", "/tiktok/jobs?limit=30"),
    )
    return {
        "accounts": [_public_account(account) for account in accounts.get("accounts", [])],
        "uploads": [_public_upload(job) for job in uploads.get("jobs", [])],
    }


def _public_account(account: dict[str, Any]) -> dict[str, Any]:
    return {
        "open_id": account.get("open_id"),
        "scope": account.get("scope", ""),
        "connected_at": account.get("connected_at"),
    }


def _public_upload(job: dict[str, Any]) -> dict[str, Any]:
    return {
        "draft_job_id": job.get("draft_job_id"),
        "job_id": job.get("job_id"),
        "mode": job.get("mode") or "draft",
        "title": job.get("title"),
        "privacy_level": job.get("privacy_level"),
        "disable_comment": bool(job.get("disable_comment")),
        "disable_duet": bool(job.get("disable_duet")),
        "disable_stitch": bool(job.get("disable_stitch")),
        "open_id": job.get("open_id"),
        "status": job.get("status"),
        "retryable": bool(job.get("retryable")),
        "tiktok_status": job.get("tiktok_status"),
        "created_at": job.get("created_at"),
        "updated_at": job.get("updated_at"),
        "message": job.get("message"),
    }


@router.get("/creator-info", dependencies=[Depends(require_ui_session)])
async def creator_info(
    open_id: str | None = Query(default=None, min_length=1, max_length=256),
) -> dict[str, Any]:
    path = "/tiktok/creator-info"
    if open_id:
        path += "?" + urlencode({"open_id": open_id})
    data = await publisher_json("GET", path)
    options = data.get("privacy_level_options")
    max_duration = data.get("max_video_post_duration_sec")
    return {
        "creator_avatar_url": str(data.get("creator_avatar_url") or ""),
        "creator_username": str(data.get("creator_username") or ""),
        "creator_nickname": str(data.get("creator_nickname") or ""),
        "privacy_level_options": [
            str(option) for option in options if isinstance(option, str) and option
        ]
        if isinstance(options, list)
        else [],
        "comment_disabled": bool(data.get("comment_disabled")),
        "duet_disabled": bool(data.get("duet_disabled")),
        "stitch_disabled": bool(data.get("stitch_disabled")),
        "max_video_post_duration_sec": max_duration if isinstance(max_duration, int) else 0,
    }


@router.get("/videos", dependencies=[Depends(require_ui_session)])
def completed_videos(limit: int = Query(default=30, ge=1, le=100)) -> dict[str, Any]:
    root = Path(jobs.JOBS_DIR).resolve()
    videos: list[dict[str, Any]] = []
    try:
        candidates = sorted(root.iterdir(), key=lambda path: path.stat().st_mtime, reverse=True)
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


@router.post("/drafts", status_code=202, dependencies=[Depends(require_ui_session)])
async def send_draft(payload: DraftRequest) -> dict[str, Any]:
    try:
        parsed = uuid.UUID(payload.job_id, version=4)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="El video seleccionado no es válido.") from exc
    if str(parsed) != payload.job_id:
        raise HTTPException(status_code=422, detail="El video seleccionado no es válido.")
    try:
        status = jobs.read_status(payload.job_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="No se encontró el video seleccionado.") from exc
    if status.get("status") != "done" or not status.get("video"):
        raise HTTPException(status_code=409, detail="El video todavía no terminó de generarse.")
    video_path = (jobs.job_dir(payload.job_id) / Path(str(status["video"])).name).resolve()
    if not video_path.is_relative_to(jobs.job_dir(payload.job_id).resolve()) or not video_path.is_file():
        raise HTTPException(status_code=404, detail="El archivo de video ya no está disponible.")
    result = await publisher_json(
        "POST",
        "/tiktok/upload-draft",
        json={"job_id": payload.job_id, "open_id": payload.open_id, "description": payload.description},
    )
    return _public_upload(result)


@router.post("/direct", status_code=202, dependencies=[Depends(require_ui_session)])
async def send_direct(payload: DirectRequest) -> dict[str, Any]:
    try:
        parsed = uuid.UUID(payload.job_id, version=4)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="El video seleccionado no es válido.") from exc
    if str(parsed) != payload.job_id:
        raise HTTPException(status_code=422, detail="El video seleccionado no es válido.")
    try:
        status = jobs.read_status(payload.job_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="No se encontró el video seleccionado.") from exc
    if status.get("status") != "done" or not status.get("video"):
        raise HTTPException(status_code=409, detail="El video todavía no terminó de generarse.")
    video_path = (jobs.job_dir(payload.job_id) / Path(str(status["video"])).name).resolve()
    if not video_path.is_relative_to(jobs.job_dir(payload.job_id).resolve()) or not video_path.is_file():
        raise HTTPException(status_code=404, detail="El archivo de video ya no está disponible.")
    result = await publisher_json(
        "POST",
        "/tiktok/upload-direct",
        json={
            "job_id": payload.job_id,
            "open_id": payload.open_id,
            "title": payload.title,
            "privacy_level": payload.privacy_level,
            "disable_comment": payload.disable_comment,
            "disable_duet": payload.disable_duet,
            "disable_stitch": payload.disable_stitch,
        },
    )
    return _public_upload(result)


@router.get("/drafts", dependencies=[Depends(require_ui_session)])
async def list_drafts() -> dict[str, Any]:
    result = await publisher_json("GET", "/tiktok/jobs?limit=50")
    return {"drafts": [_public_upload(job) for job in result.get("jobs", [])]}


@router.get("/drafts/{draft_job_id}", dependencies=[Depends(require_ui_session)])
async def get_draft(draft_job_id: str) -> dict[str, Any]:
    try:
        parsed = uuid.UUID(draft_job_id, version=4)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="No se encontró la solicitud de borrador.") from exc
    if str(parsed) != draft_job_id:
        raise HTTPException(status_code=404, detail="No se encontró la solicitud de borrador.")
    result = await publisher_json("GET", f"/tiktok/jobs/{draft_job_id}")
    return _public_upload(result)


@router.post("/drafts/{draft_job_id}/retry", status_code=202, dependencies=[Depends(require_ui_session)])
async def retry_draft(draft_job_id: str) -> dict[str, Any]:
    try:
        parsed = uuid.UUID(draft_job_id, version=4)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="No se encontró la solicitud de borrador.") from exc
    if str(parsed) != draft_job_id:
        raise HTTPException(status_code=404, detail="No se encontró la solicitud de borrador.")
    result = await publisher_json("POST", f"/tiktok/jobs/{draft_job_id}/retry")
    return _public_upload(result)
