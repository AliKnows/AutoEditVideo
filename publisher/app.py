"""OAuth y almacenamiento de tokens TikTok para el publisher independiente."""

from __future__ import annotations

import os
import secrets
import sqlite3
import asyncio
import tempfile
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any
from urllib.parse import urlencode, urlsplit

import httpx
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi import Depends, FastAPI, HTTPException, Query, Security
from fastapi.security import APIKeyHeader
from pydantic import BaseModel, Field

from publisher import content_posting, store
from publisher.buffer_client import BufferClient, BufferClientError
from publisher.buffer_service import BufferService, BufferServiceError, MIN_VIDEO_SECONDS, MAX_VIDEO_SECONDS

TIKTOK_AUTHORIZE_URL = "https://www.tiktok.com/v2/auth/authorize/"
TIKTOK_TOKEN_URL = "https://open.tiktokapis.com/v2/oauth/token/"
TIKTOK_REVOKE_URL = "https://open.tiktokapis.com/v2/oauth/revoke/"
OAUTH_SCOPES = "video.upload"
STATE_TTL_SECONDS = 600
TOKEN_REFRESH_MARGIN_SECONDS = 300
STATUS_POLL_INTERVAL_SECONDS = 10
PUBLISHER_KEY_HEADER = APIKeyHeader(name="X-Publisher-Api-Key", auto_error=False)
DRAFT_QUEUE: asyncio.Queue[str] | None = None
WORKER_TASK: asyncio.Task[None] | None = None
POLL_TASKS: dict[str, asyncio.Task[None]] = {}
STATUS_FETCH_LOCK: asyncio.Lock | None = None
LAST_STATUS_FETCH = 0.0
EDITOR_BASE_URL = ""
EDITOR_API_KEY = ""


class DraftUploadRequest(BaseModel):
    job_id: str = Field(min_length=36, max_length=36)
    open_id: str | None = Field(default=None, min_length=1, max_length=256)
    description: str | None = Field(default=None, max_length=2200)


def _setting(name: str) -> str:
    return os.getenv(name, "").strip()


def validate_settings() -> None:
    """Fail closed before serving requests when required secrets are absent."""
    environment = _setting("ENVIRONMENT")
    if environment not in {"development", "test", "production"}:
        raise RuntimeError("ENVIRONMENT debe ser development, test o production.")
    if _setting("DEBUG") and _setting("DEBUG").lower() not in {
        "0",
        "1",
        "false",
        "true",
        "no",
        "yes",
        "off",
        "on",
    }:
        raise RuntimeError("DEBUG debe ser un booleano true/false.")

    missing = [
        name
        for name in (
            "TIKTOK_CLIENT_KEY",
            "TIKTOK_CLIENT_SECRET",
            "TIKTOK_REDIRECT_URI",
            "PUBLISHER_API_KEY",
            "TOKEN_ENCRYPTION_KEY",
        )
        if not _setting(name)
    ]
    if missing:
        raise RuntimeError("Faltan variables obligatorias del publisher: " + ", ".join(missing))

    if len(_setting("PUBLISHER_API_KEY")) < 32:
        raise RuntimeError("PUBLISHER_API_KEY debe tener al menos 32 caracteres.")
    store.validate_encryption_key()

    redirect_uri = urlsplit(_setting("TIKTOK_REDIRECT_URI"))
    if redirect_uri.scheme not in {"https", "http"} or not redirect_uri.netloc:
        raise RuntimeError("TIKTOK_REDIRECT_URI debe ser una URL absoluta HTTP(S).")
    if redirect_uri.username or redirect_uri.password or redirect_uri.query or redirect_uri.fragment:
        raise RuntimeError("TIKTOK_REDIRECT_URI debe ser una URL de callback sin credenciales ni query.")
    if environment == "production":
        if redirect_uri.scheme != "https":
            raise RuntimeError("TIKTOK_REDIRECT_URI debe usar HTTPS en producción.")
        if _setting("DEBUG").lower() in {"1", "true", "yes", "on"}:
            raise RuntimeError("DEBUG debe estar desactivado en producción.")
    editor_url = urlsplit(_setting("EDITOR_BASE_URL") or "http://host.docker.internal:8000")
    if editor_url.scheme not in {"http", "https"} or not editor_url.netloc or editor_url.username:
        raise RuntimeError("EDITOR_BASE_URL debe ser una URL HTTP(S) interna válida.")


def initialize_storage() -> None:
    store.initialize_storage()


def save_oauth_state(state: str, expires_at: int) -> None:
    store.save_oauth_state(state, expires_at)


def consume_oauth_state(state: str) -> bool:
    return store.consume_oauth_state(state)


def save_tokens(tokens: dict[str, Any]) -> None:
    store.save_account(tokens)


def _load_tokens(open_id: str | None = None) -> dict[str, Any] | None:
    return store.get_account(open_id)


def delete_tokens(open_id: str | None = None) -> None:
    account = store.get_account(open_id)
    if account:
        store.delete_account(account["open_id"])


def _expires_in(value: Any, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise RuntimeError(f"TikTok devolvió un {field} inválido.")
    return value


def _scope_set(value: Any) -> set[str]:
    return {scope.strip() for scope in str(value or "").split(",") if scope.strip()}


async def get_valid_access_token(
    open_id: str | None = None,
    client: httpx.AsyncClient | None = None,
) -> str:
    """Devuelve un token vigente; persiste cada refresh token rotado por TikTok."""
    tokens = _load_tokens(open_id)
    if not tokens:
        raise RuntimeError("Conecta una cuenta TikTok antes de enviar publicaciones.")
    if "video.upload" not in _scope_set(tokens.get("scope")):
        raise RuntimeError("La cuenta debe volver a autorizar el permiso video.upload.")
    expires_at = int(tokens.get("access_token_expires_at", 0))
    if expires_at > int(time.time()) + TOKEN_REFRESH_MARGIN_SECONDS:
        return str(tokens["access_token"])
    if not tokens.get("refresh_token"):
        raise RuntimeError("TikTok no entregó refresh token; vuelve a conectar la cuenta.")
    refresh_expires_at = int(tokens.get("refresh_token_expires_at", 0))
    if refresh_expires_at and refresh_expires_at <= int(time.time()):
        raise RuntimeError("La autorización de TikTok expiró; vuelve a conectar la cuenta.")

    own_client = client is None
    if own_client:
        client = httpx.AsyncClient(timeout=30)
    try:
        response = await client.post(
            TIKTOK_TOKEN_URL,
            data={
                "client_key": _setting("TIKTOK_CLIENT_KEY"),
                "client_secret": _setting("TIKTOK_CLIENT_SECRET"),
                "grant_type": "refresh_token",
                "refresh_token": tokens["refresh_token"],
            },
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        response.raise_for_status()
        result = response.json()
        if isinstance(result, dict) and result.get("error") in {
            "invalid_grant",
            "access_token_invalid",
            "refresh_token_expired",
        }:
            raise RuntimeError("La autorización de TikTok expiró; vuelve a conectar la cuenta.")
        if (
            not isinstance(result, dict)
            or result.get("error") not in (None, "", "ok")
            or not all(result.get(name) for name in ("access_token", "refresh_token", "open_id"))
        ):
            raise RuntimeError("TikTok rechazó la renovación de autorización.")
        if result["open_id"] != tokens["open_id"]:
            raise RuntimeError("TikTok devolvió una cuenta distinta durante la renovación.")
        now = int(time.time())
        result["access_token_expires_at"] = now + _expires_in(result.get("expires_in"), "expires_in")
        result["refresh_token_expires_at"] = now + _expires_in(
            result.get("refresh_expires_in"), "refresh_expires_in"
        )
        save_tokens(result)
        if "video.upload" not in _scope_set(result.get("scope")):
            raise RuntimeError("La cuenta debe volver a autorizar el permiso video.upload.")
        return str(result["access_token"])
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code in {400, 401}:
            raise RuntimeError("La autorización de TikTok expiró; vuelve a conectar la cuenta.") from exc
        raise RuntimeError("No se pudo renovar la autorización de TikTok.") from exc
    except (httpx.HTTPError, ValueError) as exc:
        raise RuntimeError("No se pudo renovar la autorización de TikTok.") from exc
    finally:
        if own_client:
            await client.aclose()


def require_api_key(
    x_publisher_api_key: str | None = Security(PUBLISHER_KEY_HEADER),
) -> None:
    expected = _setting("PUBLISHER_API_KEY")
    if not expected:
        raise HTTPException(status_code=503, detail="Falta configurar PUBLISHER_API_KEY.")
    if not x_publisher_api_key or not secrets.compare_digest(x_publisher_api_key, expected):
        raise HTTPException(status_code=401, detail="API key del publisher inválida.")


async def _poll_draft_status(job: dict[str, Any]) -> None:
    global LAST_STATUS_FETCH
    transient_failures = 0
    while True:
        try:
            access_token = await get_valid_access_token(job["open_id"])
            assert STATUS_FETCH_LOCK is not None
            async with STATUS_FETCH_LOCK:
                wait_seconds = max(0.0, 2.1 - (time.monotonic() - LAST_STATUS_FETCH))
                if wait_seconds:
                    await asyncio.sleep(wait_seconds)
                async with httpx.AsyncClient(timeout=30, follow_redirects=False) as client:
                    remote = await content_posting.fetch_status(client, access_token, job["publish_id"])
                LAST_STATUS_FETCH = time.monotonic()
            transient_failures = 0
        except (RuntimeError, content_posting.ContentPostingError) as exc:
            code = getattr(exc, "code", "token_error")
            if code in {"RATE_LIMITED", "TIKTOK_STATUS_UNAVAILABLE"} and transient_failures < 3:
                transient_failures += 1
                await asyncio.sleep(10 * (2**transient_failures))
                continue
            next_status = (
                "REQUIRES_REAUTHORIZATION"
                if code in {"access_token_invalid", "scope_not_authorized"}
                or "autorizar" in str(exc)
                or "expiró" in str(exc)
                or "conectada" in str(exc)
                or "Conecta" in str(exc)
                or "conectada" in str(exc)
                or "Conecta" in str(exc)
                else "FAILED"
            )
            store.update_draft_job(job["id"], status=next_status, error=f"{code}: {exc}"[:500])
            return
        status = remote["status"]
        if status == "SEND_TO_USER_INBOX":
            store.update_draft_job(job["id"], status="DRAFT_UPLOADED", tiktok_status=status, error=None)
            return
        if status == "PUBLISH_COMPLETE":
            store.update_draft_job(job["id"], status="PUBLISHED_BY_USER", tiktok_status=status, error=None)
            return
        if status == "FAILED":
            reason = str(remote.get("fail_reason", "unknown"))[:100]
            store.update_draft_job(job["id"], status="FAILED", tiktok_status=status, error=f"TikTok reportó: {reason}.")
            return
        store.update_draft_job(job["id"], status="PROCESSING", tiktok_status=status, error=None)
        await asyncio.sleep(10)


def _schedule_status_poll(job: dict[str, Any]) -> None:
    if job["id"] in POLL_TASKS:
        return
    task = asyncio.create_task(_poll_draft_status(job), name=f"tiktok-status-{job['id']}")
    POLL_TASKS[job["id"]] = task
    task.add_done_callback(lambda completed, key=job["id"]: _finish_status_poll(key, completed))


def _finish_status_poll(upload_id: str, task: asyncio.Task[None]) -> None:
    POLL_TASKS.pop(upload_id, None)
    if not task.cancelled() and task.exception() is not None:
        try:
            store.update_draft_job(
                upload_id,
                status="FAILED",
                error="No se pudo registrar el estado final del borrador.",
            )
        except (KeyError, OSError, sqlite3.Error):
            pass


async def _process_draft_upload(upload_id: str) -> None:
    job = store.get_draft_job(upload_id)
    if not job:
        return
    if job["status"] in {"PROCESSING", "UPLOADING"} and job.get("publish_id"):
        _schedule_status_poll(job)
        return

    store.update_draft_job(upload_id, status="VALIDATING", attempts=int(job["attempts"]) + 1, error=None)
    temporary_path: Path | None = None
    retry_safe = True
    try:
        account = store.get_account(job["open_id"])
        if not account:
            raise RuntimeError("La cuenta TikTok ya no está conectada.")
        if "video.upload" not in _scope_set(account.get("scope")):
            raise RuntimeError("La cuenta debe volver a autorizar el permiso video.upload.")
        access_token = await get_valid_access_token(job["open_id"])
        with tempfile.NamedTemporaryFile(prefix="publisher-", suffix=".mp4", delete=False) as temp:
            temporary_path = Path(temp.name)
        async with httpx.AsyncClient(timeout=httpx.Timeout(300, connect=15), follow_redirects=False) as editor_client:
            await content_posting.download_editor_video(
                editor_client,
                _setting("EDITOR_BASE_URL") or "http://host.docker.internal:8000",
                _setting("OBSERVA1_API_KEY"),
                job["editor_job_id"],
                temporary_path,
            )
        video = content_posting.validate_video(temporary_path)
        retry_safe = False
        store.update_draft_job(
            upload_id,
            status="INITIALIZING",
            file_size=video["size"],
            retry_safe=False,
        )
        async with httpx.AsyncClient(timeout=httpx.Timeout(600, connect=15), follow_redirects=False) as tiktok_client:
            publish_id, upload_url = await content_posting.initialize_draft(
                tiktok_client, access_token, video["size"]
            )
            store.update_draft_job(upload_id, status="UPLOADING", publish_id=publish_id)
            await content_posting.transfer_file(
                tiktok_client,
                upload_url,
                temporary_path,
                video["size"],
                video["mime_type"],
            )
        store.update_draft_job(upload_id, status="PROCESSING", tiktok_status="PROCESSING_UPLOAD")
        _schedule_status_poll(store.get_draft_job(upload_id))
    except content_posting.ContentPostingError as exc:
        status = "REQUIRES_REAUTHORIZATION" if exc.code in {"access_token_invalid", "scope_not_authorized"} else "FAILED"
        store.update_draft_job(
            upload_id,
            status=status,
            error=f"{exc.code}: {exc}"[:500],
            retry_safe=retry_safe,
        )
    except (RuntimeError, OSError, sqlite3.Error, ValueError) as exc:
        status = (
            "REQUIRES_REAUTHORIZATION"
            if any(term in str(exc) for term in ("autorizar", "expiró", "conectada", "Conecta"))
            else "FAILED"
        )
        store.update_draft_job(upload_id, status=status, error=str(exc)[:500], retry_safe=retry_safe)
    finally:
        if temporary_path:
            temporary_path.unlink(missing_ok=True)


async def _draft_worker() -> None:
    assert DRAFT_QUEUE is not None
    while True:
        upload_id = await DRAFT_QUEUE.get()
        try:
            await _process_draft_upload(upload_id)
        except Exception:
            store.update_draft_job(
                upload_id,
                status="FAILED",
                error="El worker detectó un error interno controlado.",
            )
        finally:
            DRAFT_QUEUE.task_done()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    global DRAFT_QUEUE, WORKER_TASK, STATUS_FETCH_LOCK, LAST_STATUS_FETCH
    validate_settings()
    initialize_storage()
    DRAFT_QUEUE = asyncio.Queue()
    STATUS_FETCH_LOCK = asyncio.Lock()
    LAST_STATUS_FETCH = 0.0
    POLL_TASKS.clear()
    for job in store.pending_draft_jobs():
        if job["status"] in {"INITIALIZING", "UPLOADING"} and not job.get("publish_id"):
            store.update_draft_job(
                job["id"],
                status="FAILED",
                error="La inicialización fue interrumpida; resultado incierto y no reintentado.",
            )
        elif job["status"] == "VALIDATING":
            store.update_draft_job(job["id"], status="PENDING", error=None)
            DRAFT_QUEUE.put_nowait(job["id"])
        elif job["status"] in {"INITIALIZING", "UPLOADING"} and job.get("publish_id"):
            store.update_draft_job(job["id"], status="PROCESSING")
            _schedule_status_poll(store.get_draft_job(job["id"]))
        elif job["status"] == "PROCESSING":
            _schedule_status_poll(job)
        else:
            DRAFT_QUEUE.put_nowait(job["id"])
    WORKER_TASK = asyncio.create_task(_draft_worker(), name="tiktok-draft-worker")
    try:
        yield
    finally:
        WORKER_TASK.cancel()
        try:
            await WORKER_TASK
        except asyncio.CancelledError:
            pass
        for task in tuple(POLL_TASKS.values()):
            task.cancel()
        if POLL_TASKS:
            await asyncio.gather(*POLL_TASKS.values(), return_exceptions=True)
        POLL_TASKS.clear()
        DRAFT_QUEUE = None
        WORKER_TASK = None
        STATUS_FETCH_LOCK = None


app = FastAPI(
    title="TikTok Publisher",
    description="OAuth y envío de videos como borradores a TikTok.",
    version="0.2.0",
    lifespan=lifespan,
)


@app.get("/health", tags=["operacion"])
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/tiktok/connect", tags=["tiktok"], dependencies=[Depends(require_api_key)])
def tiktok_connect() -> RedirectResponse:
    client_key = _setting("TIKTOK_CLIENT_KEY")
    redirect_uri = _setting("TIKTOK_REDIRECT_URI")
    if not client_key or not _setting("TIKTOK_CLIENT_SECRET") or not redirect_uri:
        raise HTTPException(
            status_code=503,
            detail="Configura TIKTOK_CLIENT_KEY, TIKTOK_CLIENT_SECRET y TIKTOK_REDIRECT_URI.",
        )
    state = secrets.token_urlsafe(32)
    save_oauth_state(state, int(time.time()) + STATE_TTL_SECONDS)
    query = urlencode(
        {
            "client_key": client_key,
            "response_type": "code",
            "scope": OAUTH_SCOPES,
            "redirect_uri": redirect_uri,
            "state": state,
        }
    )
    return RedirectResponse(f"{TIKTOK_AUTHORIZE_URL}?{query}", status_code=302)


@app.get("/tiktok/callback", response_class=HTMLResponse, tags=["tiktok"])
async def tiktok_callback(
    code: str | None = Query(default=None),
    state: str | None = Query(default=None),
    error: str | None = Query(default=None),
) -> HTMLResponse:
    if not state or not consume_oauth_state(state):
        raise HTTPException(status_code=400, detail="El state OAuth es inválido o expiró.")
    if error:
        raise HTTPException(status_code=400, detail="TikTok canceló o rechazó la autorización.")
    if not code:
        raise HTTPException(status_code=400, detail="TikTok no devolvió un código de autorización.")

    required = (
        _setting("TIKTOK_CLIENT_KEY"),
        _setting("TIKTOK_CLIENT_SECRET"),
        _setting("TIKTOK_REDIRECT_URI"),
    )
    if not all(required):
        raise HTTPException(status_code=503, detail="La configuración OAuth de TikTok está incompleta.")

    async with httpx.AsyncClient(timeout=30) as client:
        try:
            response = await client.post(
                TIKTOK_TOKEN_URL,
                data={
                    "client_key": required[0],
                    "client_secret": required[1],
                    "code": code,
                    "grant_type": "authorization_code",
                    "redirect_uri": required[2],
                },
                headers={"Content-Type": "application/x-www-form-urlencoded"},
            )
            response.raise_for_status()
            result = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise HTTPException(
                status_code=502,
                detail="No se pudo completar el intercambio OAuth con TikTok.",
            ) from exc

    if (
        not isinstance(result, dict)
        or result.get("error") not in (None, "", "ok")
        or not result.get("access_token")
        or not result.get("refresh_token")
        or not result.get("open_id")
        or "video.upload" not in _scope_set(result.get("scope"))
    ):
        raise HTTPException(status_code=502, detail="TikTok rechazó el código de autorización.")
    now = int(time.time())
    try:
        result["access_token_expires_at"] = now + _expires_in(result.get("expires_in"), "expires_in")
        result["refresh_token_expires_at"] = now + _expires_in(
            result.get("refresh_expires_in"), "refresh_expires_in"
        )
        save_tokens(result)
    except (RuntimeError, OSError, sqlite3.Error, ValueError) as exc:
        raise HTTPException(status_code=503, detail="No se pudo guardar la autorización de TikTok.") from exc

    return HTMLResponse(
        "<!doctype html><html lang='es'><meta charset='utf-8'>"
        "<title>TikTok conectado</title><body><h1>Cuenta TikTok conectada</h1>"
        "<p>La autorización quedó guardada de forma cifrada. Ya puedes cerrar esta ventana.</p>"
        "</body></html>"
    )


@app.get("/tiktok/connection", tags=["tiktok"], dependencies=[Depends(require_api_key)])
def tiktok_connection() -> dict[str, bool]:
    """Estado no sensible de la conexión, útil para el CRM y la fase de subida."""
    return {"connected": bool(store.list_accounts())}


@app.get("/tiktok/accounts", tags=["tiktok"], dependencies=[Depends(require_api_key)])
def tiktok_accounts() -> dict[str, Any]:
    return {"accounts": store.list_accounts()}


@app.post("/tiktok/disconnect", tags=["tiktok"], dependencies=[Depends(require_api_key)])
async def tiktok_disconnect(open_id: str | None = Query(default=None)) -> dict[str, bool]:
    """Revoke the remote grant, then remove the encrypted local token bundle."""
    accounts = store.list_accounts()
    if open_id is None and len(accounts) > 1:
        raise HTTPException(status_code=409, detail="Indica open_id porque hay varias cuentas conectadas.")
    if not accounts:
        return {"connected": False}
    tokens = _load_tokens(open_id)
    if tokens is None:
        return {"connected": False}
    active = [
        job
        for job in store.list_draft_jobs(tokens["open_id"], 100)
        if job["status"] in {"PENDING", "VALIDATING", "INITIALIZING", "UPLOADING", "PROCESSING"}
    ]
    if active:
        raise HTTPException(status_code=409, detail="Espera a que termine la carga activa antes de desconectar.")
    access_token = tokens.get("access_token")
    if not access_token:
        raise HTTPException(status_code=503, detail="No se pudo revocar la autorización guardada.")
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            response = await client.post(
                TIKTOK_REVOKE_URL,
                data={
                    "client_key": _setting("TIKTOK_CLIENT_KEY"),
                    "client_secret": _setting("TIKTOK_CLIENT_SECRET"),
                    "token": access_token,
                },
                headers={"Content-Type": "application/x-www-form-urlencoded"},
            )
            response.raise_for_status()
            if response.content:
                result = response.json()
                if not isinstance(result, dict) or result.get("error") not in (None, "", "ok"):
                    raise ValueError("remote revoke rejected")
        delete_tokens(tokens["open_id"])
    except (httpx.HTTPError, ValueError, OSError, sqlite3.Error) as exc:
        raise HTTPException(
            status_code=502,
            detail="No se pudo confirmar la desconexión con TikTok.",
        ) from exc
    return {"connected": bool(store.list_accounts())}


def _select_tiktok_account(open_id: str | None) -> dict[str, Any]:
    if open_id:
        account = store.get_account(open_id)
    else:
        accounts = store.list_accounts()
        if len(accounts) > 1:
            raise HTTPException(status_code=409, detail="Indica open_id si hay varias cuentas conectadas.")
        account = store.get_account(accounts[0]["open_id"]) if accounts else None
    if account is None:
        raise HTTPException(status_code=409, detail="Conecta una cuenta TikTok antes de enviar un borrador.")
    if "video.upload" not in _scope_set(account.get("scope")):
        raise HTTPException(status_code=403, detail="La cuenta debe autorizar el permiso video.upload.")
    return account


@app.post(
    "/tiktok/upload-draft",
    status_code=202,
    tags=["tiktok"],
    dependencies=[Depends(require_api_key)],
)
async def upload_draft(request: DraftUploadRequest) -> dict[str, Any]:
    try:
        parsed = uuid.UUID(request.job_id, version=4)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="job_id debe ser un UUID v4 canónico.") from exc
    if str(parsed) != request.job_id:
        raise HTTPException(status_code=422, detail="job_id debe ser un UUID v4 canónico.")
    account = _select_tiktok_account(request.open_id)
    existing = store.find_draft_job(account["open_id"], request.job_id)
    if existing:
        return _public_draft_job(existing)
    try:
        draft_job, created = store.create_draft_job(
            str(uuid.uuid4()), account["open_id"], request.job_id, request.description
        )
    except store.DraftLimitReached as exc:
        raise HTTPException(
            status_code=429,
            detail="Hay cinco borradores pendientes de esta cuenta en las últimas 24 horas.",
        ) from exc
    if created:
        if DRAFT_QUEUE is None:
            store.update_draft_job(
                draft_job["id"],
                status="FAILED",
                error="El worker de publicación no está disponible.",
                retry_safe=True,
            )
            raise HTTPException(status_code=503, detail="El worker de publicación no está disponible.")
        DRAFT_QUEUE.put_nowait(draft_job["id"])
    return _public_draft_job(draft_job)


@app.get("/tiktok/jobs", tags=["tiktok"], dependencies=[Depends(require_api_key)])
def list_tiktok_jobs(
    open_id: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=100),
) -> dict[str, Any]:
    return {"jobs": [_public_draft_job(job) for job in store.list_draft_jobs(open_id, limit)]}


@app.post(
    "/tiktok/jobs/{draft_job_id}/retry",
    status_code=202,
    tags=["tiktok"],
    dependencies=[Depends(require_api_key)],
)
def retry_tiktok_job(draft_job_id: str) -> dict[str, Any]:
    try:
        parsed = uuid.UUID(draft_job_id, version=4)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="Carga no encontrada.") from exc
    if str(parsed) != draft_job_id:
        raise HTTPException(status_code=404, detail="Carga no encontrada.")
    if store.get_draft_job(draft_job_id) is None:
        raise HTTPException(status_code=404, detail="Carga no encontrada.")
    try:
        retried = store.retry_draft_job(draft_job_id)
    except store.DraftLimitReached as exc:
        raise HTTPException(
            status_code=429,
            detail="Hay cinco borradores pendientes de esta cuenta en las últimas 24 horas.",
        ) from exc
    if retried is None:
        raise HTTPException(
            status_code=409,
            detail="Este envío no se puede reintentar de forma segura. Revisa su estado en TikTok.",
        )
    if DRAFT_QUEUE is None:
        store.update_draft_job(
            draft_job_id,
            status="FAILED",
            error="El worker de publicación no está disponible.",
            retry_safe=True,
        )
        raise HTTPException(status_code=503, detail="El worker de publicación no está disponible.")
    DRAFT_QUEUE.put_nowait(draft_job_id)
    return _public_draft_job(retried)


@app.get("/tiktok/jobs/{draft_job_id}", tags=["tiktok"], dependencies=[Depends(require_api_key)])
def get_tiktok_job(draft_job_id: str) -> dict[str, Any]:
    try:
        parsed = uuid.UUID(draft_job_id, version=4)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="Carga no encontrada.") from exc
    if str(parsed) != draft_job_id:
        raise HTTPException(status_code=404, detail="Carga no encontrada.")
    job = store.get_draft_job(draft_job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Carga no encontrada.")
    return _public_draft_job(job, include_history=True)


# ---------------------------------------------------------------------------
# Rutas de Buffer (publicaci\u00f3n de videos mediante Buffer API)
# ---------------------------------------------------------------------------

def _get_buffer_client() -> BufferClient:
    """Construye un cliente de Buffer desde las variables de entorno."""
    api_key = os.getenv("BUFFER_API_KEY", "").strip()
    base_url = os.getenv("BUFFER_BASE_URL", "https://api.buffer.com").strip()
    org_id = os.getenv("BUFFER_ORGANIZATION_ID", "").strip()
    if not api_key:
        raise HTTPException(
            status_code=503,
            detail="BUFFER_API_KEY no est\u00e1 configurada en el Publisher.",
        )
    if not org_id:
        raise HTTPException(
            status_code=503,
            detail="BUFFER_ORGANIZATION_ID no est\u00e1 configurada en el Publisher.",
        )
    return BufferClient(api_key=api_key, organization_id=org_id, base_url=base_url)


@app.get("/buffer/verify", tags=["buffer"], dependencies=[Depends(require_api_key)])
async def buffer_verify() -> dict[str, Any]:
    """Verifica credenciales de Buffer y retorna estado de conexi\u00f3n."""
    client = _get_buffer_client()
    try:
        return await client.verify_credentials()
    except BufferClientError as exc:
        return {
            "connected": False,
            "provider": "buffer",
            "error": exc.code,
            "message": exc.message,
        }
    finally:
        await client.close()


@app.get("/buffer/channels", tags=["buffer"], dependencies=[Depends(require_api_key)])
async def buffer_channels() -> dict[str, Any]:
    """Lista canales disponibles en Buffer."""
    client = _get_buffer_client()
    try:
        return await client.list_profiles()
    except BufferClientError as exc:
        return {"channels": [], "error": exc.code, "message": exc.message}
    finally:
        await client.close()


class _BufferPublishRequest(BaseModel):
    channel_id: str
    local_job_id: str
    local_video_path: str
    video_size_bytes: int
    video_mime_type: str
    text: str
    method: str = "automatic"
    scheduled_at: str | None = None


@app.post("/buffer/publications", tags=["buffer"], dependencies=[Depends(require_api_key)])
async def buffer_create_publication(
    request: _BufferPublishRequest,
) -> dict[str, Any]:
    """Crea una publicaci\u00f3n en Buffer a partir de un video del generador."""
    # Validar duraci\u00f3n: el generador ya valida 30-60s, pero se revalida ac\u00e1.
    # La duraci\u00f3n real del video se obtendr\u00eda de ffprobe; aqu\u00ed se asume
    # que el generador ya la verific\u00f3 antes de marcar el job como 'done'.
    client = _get_buffer_client()
    service = BufferService(client)
    try:
        publication = await service.create_publication(
            channel_id=request.channel_id,
            local_job_id=request.local_job_id,
            local_video_path=request.local_video_path,
            video_size_bytes=request.video_size_bytes,
            video_mime_type=request.video_mime_type,
            text=request.text,
            method=request.method,  # type: ignore[arg-type]
            scheduled_at=request.scheduled_at,
        )
        return {
            "publication_id": publication.publication_id,
            "channel_id": publication.channel_id,
            "media_id": publication.media_id,
            "status": publication.status,
            "method": publication.method,
            "scheduled_at": publication.scheduled_at,
            "error": publication.error,
            "created_at": publication.created_at,
            "updated_at": publication.updated_at,
            "message": publication.error or "Publicaci\u00f3n creada en Buffer.",
        }
    except BufferServiceError as exc:
        raise HTTPException(
            status_code=400,
            detail=exc.message,
        ) from exc
    except BufferClientError as exc:
        raise HTTPException(
            status_code=502,
            detail=exc.message,
        ) from exc
    finally:
        await client.close()


@app.get("/buffer/publications", tags=["buffer"], dependencies=[Depends(require_api_key)])
async def buffer_list_publications(
    limit: int = Query(default=50, ge=1, le=100),
) -> dict[str, Any]:
    """Lista el historial de publicaciones de Buffer."""
    rows = store.list_buffer_publications(limit=limit)
    return {
        "publications": [
            {
                "publication_id": row["publication_id"],
                "channel_id": row["channel_id"],
                "media_id": row["media_id"],
                "status": row["status"],
                "method": row["method"],
                "scheduled_at": row.get("scheduled_at"),
                "error": row.get("error"),
                "created_at": row.get("created_at"),
                "updated_at": row.get("updated_at"),
                "message": row.get("error") or f"Publicaci\u00f3n en estado {row['status']}.",
            }
            for row in rows
        ]
    }


@app.get(
    "/buffer/publications/{publication_id}",
    tags=["buffer"],
    dependencies=[Depends(require_api_key)],
)
async def buffer_get_publication(publication_id: str) -> dict[str, Any]:
    """Consulta el estado de una publicaci\u00f3n de Buffer y lo sincroniza."""
    client = _get_buffer_client()
    service = BufferService(client)
    try:
        publication = await service.get_publication_status(publication_id)
        if publication is None:
            raise HTTPException(status_code=404, detail="Publicaci\u00f3n no encontrada.")
        return {
            "publication_id": publication.publication_id,
            "channel_id": publication.channel_id,
            "media_id": publication.media_id,
            "status": publication.status,
            "method": publication.method,
            "scheduled_at": publication.scheduled_at,
            "error": publication.error,
            "created_at": publication.created_at,
            "updated_at": publication.updated_at,
            "message": publication.error
            or f"Publicaci\u00f3n en estado {publication.status}.",
        }
    except HTTPException:
        raise
    except BufferClientError as exc:
        raise HTTPException(status_code=502, detail=exc.message) from exc
    finally:
        await client.close()


def _public_draft_job(job: dict[str, Any], include_history: bool = False) -> dict[str, Any]:
    messages = {
        "PENDING": "Solicitud recibida.",
        "VALIDATING": "Validando el video generado.",
        "INITIALIZING": "Iniciando la carga de borrador en TikTok.",
        "UPLOADING": "Transfiriendo el video a TikTok.",
        "PROCESSING": "TikTok está procesando el video.",
        "DRAFT_UPLOADED": "Tu video se envió a la bandeja de entrada de TikTok. Abre TikTok, revisa el borrador y finaliza la publicación desde la aplicación.",
        "PUBLISHED_BY_USER": "TikTok confirmó que el usuario publicó el contenido.",
        "REQUIRES_REAUTHORIZATION": "La cuenta debe volver a autorizarse en TikTok.",
    }
    result = {
        "draft_job_id": job["id"],
        "job_id": job["editor_job_id"],
        "description": job.get("description"),
        "open_id": job["open_id"],
        "publish_id": job.get("publish_id"),
        "status": job["status"],
        "tiktok_status": job.get("tiktok_status"),
        "file_size_bytes": job.get("file_size"),
        "attempts": job["attempts"],
        "retryable": bool(job.get("retry_safe")) and not job.get("publish_id"),
        "created_at": job["created_at"],
        "updated_at": job["updated_at"],
        "message": job.get("error") or messages.get(job["status"], "TikTok no devolvió un estado reconocido."),
    }
    if include_history:
        result["status_history"] = store.list_draft_events(job["id"])
    return result
