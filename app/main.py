"""Rutas FastAPI y validación de subida para Observa1 (T5).

Implementa los endpoints de creación, consulta y descarga de trabajos de video
vertical 9:16 (Specs S1, S4, S5, S6).
"""

from __future__ import annotations

import shutil
import uuid
import logging
import secrets
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, Request, Response, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from fastapi.exceptions import RequestValidationError

from app import database, jobs, propiedades, render, script, buffer, tiktok
from app.config import get_settings
from app.models import (
    ConfigResponse,
    ErrorResponse,
    HealthResponse,
    JobCreatedResponse,
    JobStatusResponse,
)

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp"}
VIDEO_EXTENSIONS = {".mp4", ".mov"}
ALLOWED_EXTENSIONS = IMAGE_EXTENSIONS | VIDEO_EXTENSIONS
CHUNK_SIZE = 1024 * 1024  # 1 MB


def _max_files() -> int:
    return get_settings().max_files


def _max_file_mb() -> int:
    return get_settings().max_file_mb


def _process_job(job_id: str) -> None:
    """Ejecuta el pipeline guion -> render para un trabajo en cola.

    MVP2: al finalizar (done/error) actualiza el estado en la tabla
    ``trabajos_video`` si el trabajo está vinculado a una propiedad.
    Se maneja el ciclo de vida inline para capturar excepciones y evitar
    que una falla de render mate al worker único.
    """
    from app.database import SessionLocal
    from app.repositories import actualizar_trabajo_video

    status_inicial = jobs.read_status(job_id)
    fields = status_inicial.get("fields", {})
    propiedad_id = fields.get("propiedad_id")

    jobs.update_status(job_id, status="processing")
    try:
        scenes = script.generate_scenes(
            str(fields.get("contexto") or fields.get("descripcion") or ""),
            fields,
            num_files=len(status_inicial.get("files", [])),
            target_duration=int(
                fields.get("duracion_segundos", script.MIN_TOTAL_SECONDS)
            ),
        )

        jdir = jobs.job_dir(job_id)
        output_filename = "video.mp4"
        render.render_video(
            job_id=job_id,
            files=status_inicial.get("files", []),
            scenes=scenes,
            output_path=jdir / output_filename,
            debug_dir=jdir / "debug",
        )

        jobs.update_status(job_id, status="done", video=output_filename)
        if propiedad_id:
            with SessionLocal() as db:
                actualizar_trabajo_video(
                    db, job_id, estado="done", ruta_video=output_filename
                )
    except Exception as exc:  # noqa: BLE001 - se persiste el error para la UI
        jobs.update_status(job_id, status="error", error=str(exc))
        if propiedad_id:
            with SessionLocal() as db:
                actualizar_trabajo_video(db, job_id, estado="error", ruta_video=None)


job_queue = jobs.JobQueue(_process_job)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Inicializa la BD de propiedades, recupera trabajos (CA1.8) y arranca el worker."""
    database.init_db()
    jobs.recover_interrupted_jobs()
    job_queue.start()
    yield
    job_queue.stop()


STATIC_DIR = Path(__file__).parent / "static"

app = FastAPI(
    title="Observa1 — Video Vertical Automático",
    description="API REST para generar videos inmobiliarios verticales.",
    version="1.1.0",
    lifespan=lifespan,
)

_settings = get_settings()
if _settings.cors_origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(_settings.cors_origins),
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type", "X-Observa1-Api-Key"],
    )

app.include_router(propiedades.router)
app.include_router(tiktok.router)
app.include_router(buffer.router)

logger = logging.getLogger("observa1")


@app.middleware("http")
async def request_log(request: Request, call_next):
    started = time.monotonic()
    response = await call_next(request)
    elapsed_ms = round((time.monotonic() - started) * 1000, 1)
    logger.info(
        "http request",
        extra={
            "method": request.method,
            "path": request.url.path,
            "status": response.status_code,
            "duration_ms": elapsed_ms,
        },
    )
    return response


@app.exception_handler(RequestValidationError)
async def validation_error_handler(_request: Request, exc: RequestValidationError):
    message = "Los datos enviados no cumplen el contrato de la API."
    return JSONResponse(
        status_code=422,
        content={"detail": message, "errors": exc.errors()},
    )


def require_api_key(request: Request) -> None:
    settings = get_settings()
    if not settings.api_key:
        return
    if (
        not secrets.compare_digest(request.headers.get("X-Observa1-Api-Key", ""), settings.api_key)
        and not tiktok.is_ui_session_valid(request)
    ):
        raise HTTPException(
            status_code=401,
            detail="Falta una clave API válida.",
        )


@app.get("/health", response_model=HealthResponse, tags=["operacion"])
@app.get("/health/live", response_model=HealthResponse, tags=["operacion"], include_in_schema=False)
def health() -> dict[str, str]:
    """Comprobación de vida del servicio."""
    return {"status": "ok"}


@app.get("/health/ready", response_model=HealthResponse, tags=["operacion"])
def readiness() -> dict[str, str]:
    """Indica que el directorio de trabajos es utilizable."""
    settings = get_settings()
    try:
        jobs.JOBS_DIR.mkdir(parents=True, exist_ok=True)
        jobs.JOBS_DIR.resolve(strict=True)
    except OSError as exc:
        raise HTTPException(
            status_code=503,
            detail=f"El almacenamiento de trabajos no está disponible: {exc}",
        ) from exc
    return {"status": "ok"}


@app.get(
    "/api/config",
    response_model=ConfigResponse,
    tags=["configuracion"],
)
@app.get(
    "/api/v1/config",
    response_model=ConfigResponse,
    tags=["configuracion"],
)
def get_config() -> dict[str, Any]:
    """Configuración pública y estado del motor de guion para la UI."""
    return {
        "max_files": _max_files(),
        "max_file_mb": _max_file_mb(),
        "accepted_extensions": sorted(ALLOWED_EXTENSIONS),
        "marketing_phrases": list(script.MARKETING_PHRASES),
        "ai": script.get_ai_status(),
        "auth_required": bool(get_settings().api_key),
    }


@app.get("/favicon.ico", include_in_schema=False)
def favicon() -> Response:
    """Evita errores 404 automáticos del navegador al pedir /favicon.ico."""
    return Response(status_code=204)


@app.get("/")
def index() -> FileResponse:
    """Sirve la única página HTML (mobile-first, S7)."""
    return FileResponse(STATIC_DIR / "index.html")


@app.post(
    "/api/jobs",
    status_code=202,
    response_model=JobCreatedResponse,
    responses={400: {"model": ErrorResponse}},
    tags=["trabajos"],
)
@app.post(
    "/api/v1/jobs",
    status_code=202,
    response_model=JobCreatedResponse,
    responses={400: {"model": ErrorResponse}},
    tags=["trabajos"],
)
async def create_video_job(
    files: list[UploadFile] = File(...),
    contexto: str = Form(""),
    descripcion: str = Form(""),
    titulo: str = Form(""),
    precio: str = Form(""),
    ubicacion: str = Form(""),
    detalles: str = Form(""),
    telefono: str = Form(script.DEFAULT_PHONE),
    asesor: str = Form(script.DEFAULT_ADVISOR),
    frases: list[str] | None = Form(None),
    duracion_segundos: int = Form(script.MIN_TOTAL_SECONDS),
    propiedad_id: str | None = Form(None),
    db: Session = Depends(database.get_db),
    _authorized: None = Depends(require_api_key),
) -> JSONResponse:
    """Valida archivos y contexto, guarda en disco con nombres propios y encola.

    Si se envía ``propiedad_id``, se valida que exista y se vincula el trabajo
    a esa propiedad en la base de datos (MVP2).
    """
    max_files = _max_files()
    max_mb = _max_file_mb()
    max_bytes = max_mb * 1024 * 1024

    if not files:
        raise HTTPException(
            status_code=400,
            detail="Debes cargar al menos una imagen o un video.",
        )
    if len(files) > max_files:
        raise HTTPException(
            status_code=400,
            detail=(
                f"Demasiados archivos ({len(files)}). "
                f"El máximo permitido es {max_files}."
            ),
        )

    if not script.MIN_TOTAL_SECONDS <= duracion_segundos <= script.MAX_TOTAL_SECONDS:
        raise HTTPException(
            status_code=400,
            detail="La duración debe estar entre 30 y 60 segundos.",
        )

    if propiedad_id is not None:
        from app.repositories import obtener_propiedad

        if not obtener_propiedad(db, propiedad_id):
            raise HTTPException(
                status_code=400,
                detail=f"La propiedad '{propiedad_id}' no existe.",
            )

    text_context = (contexto or descripcion).strip()
    clean_fields = {
        "contexto": text_context,
        "descripcion": text_context,
        "titulo": titulo.strip(),
        "precio": precio.strip(),
        "ubicacion": ubicacion.strip(),
        "detalles": detalles.strip(),
        "telefono": telefono.strip() or script.DEFAULT_PHONE,
        "asesor": asesor.strip() or script.DEFAULT_ADVISOR,
        "frases": [
            phrase.strip()
            for phrase in (frases or [])
            if phrase.strip() and len(phrase.strip()) <= script.MAX_SCENE_CHARS
        ][:script.MAX_MARKETING_PHRASES],
        "duracion_segundos": duracion_segundos,
        "propiedad_id": propiedad_id,
    }

    if not text_context and not clean_fields["titulo"]:
        raise HTTPException(
            status_code=400,
            detail="Escribe un Contexto en texto para generar el guion del video.",
        )

    job_id = jobs.create_job(clean_fields)
    input_dir = jobs.job_dir(job_id) / "input"
    saved_files: list[dict[str, str]] = []

    try:
        for idx, upload in enumerate(files):
            safe_label = _safe_label(upload.filename)
            ext = Path(safe_label).suffix.lower()

            if ext not in ALLOWED_EXTENSIONS:
                raise HTTPException(
                    status_code=400,
                    detail=(
                        f"Formato no permitido para '{safe_label}'. "
                        "Solo se aceptan imágenes (JPG, JPEG, PNG, WEBP) "
                        "y videos (MP4, MOV)."
                    ),
                )

            expected_kind = "image" if ext in IMAGE_EXTENSIONS else "video"
            first_chunk = await upload.read(CHUNK_SIZE)
            if not first_chunk:
                raise HTTPException(
                    status_code=400,
                    detail=f"El archivo '{safe_label}' está vacío.",
                )

            detected = _detect_real_media(first_chunk)
            if detected is None:
                raise HTTPException(
                    status_code=400,
                    detail=(
                        f"El contenido real de '{safe_label}' no corresponde "
                        "a una imagen o video válido (JPG, PNG, WEBP, MP4 o MOV)."
                    ),
                )

            real_kind, canonical_ext = detected
            if real_kind != expected_kind:
                raise HTTPException(
                    status_code=400,
                    detail=(
                        f"La extensión de '{safe_label}' no coincide con su "
                        "tipo real de archivo."
                    ),
                )

            # CA4.5 / CA4.6: nombre propio generado por el servidor, sin usar nombre de origen
            server_name = f"{idx:03d}_{uuid.uuid4().hex[:8]}{canonical_ext}"
            dest_path = input_dir / server_name

            total_written = len(first_chunk)
            if total_written > max_bytes:
                raise HTTPException(
                    status_code=400,
                    detail=(
                        f"El archivo '{safe_label}' supera el tamaño máximo "
                        f"permitido de {max_mb} MB."
                    ),
                )

            with dest_path.open("wb") as out:
                out.write(first_chunk)
                while True:
                    chunk = await upload.read(CHUNK_SIZE)
                    if not chunk:
                        break
                    total_written += len(chunk)
                    if total_written > max_bytes:
                        raise HTTPException(
                            status_code=400,
                            detail=(
                                f"El archivo '{safe_label}' supera el tamaño máximo "
                                f"permitido de {max_mb} MB."
                            ),
                        )
                    out.write(chunk)

            saved_files.append({"path": str(dest_path), "type": real_kind})
    except Exception:
        shutil.rmtree(jobs.job_dir(job_id), ignore_errors=True)
        raise

    jobs.update_status(job_id, files=saved_files)

    # MVP2: vincular trabajo y archivos a la propiedad si se indicó una.
    if propiedad_id is not None:
        from app.repositories import (
            agregar_archivo_propiedad,
            crear_trabajo_video,
        )

        crear_trabajo_video(
            db,
            job_id=job_id,
            propiedad_id=propiedad_id,
            estado="queued",
            duracion_segundos=duracion_segundos,
        )
        for idx, sf in enumerate(saved_files):
            agregar_archivo_propiedad(
                db,
                propiedad_id=propiedad_id,
                nombre_servidor=Path(sf["path"]).name,
                tipo=sf["type"],
                orden=idx,
                ruta_archivo=sf["path"],
            )

    job_queue.submit(job_id)
    return JSONResponse(
        status_code=202,
        content={"job_id": job_id, "status": "queued"},
    )


@app.get(
    "/api/jobs/{job_id}",
    response_model=JobStatusResponse,
    tags=["trabajos"],
)
@app.get(
    "/api/v1/jobs/{job_id}",
    response_model=JobStatusResponse,
    tags=["trabajos"],
)
def get_job_status_versioned(
    job_id: str,
    request: Request,
    _authorized: None = Depends(require_api_key),
) -> dict[str, Any]:
    data = get_job_status(job_id)
    if data.get("video_url"):
        prefix = "/api/v1" if request.url.path.startswith("/api/v1") else "/api"
        data["video_url"] = f"{prefix}/jobs/{job_id}/video"
    return data


def get_job_status(job_id: str) -> dict[str, Any]:
    """Devuelve el estado actual del trabajo (queued, processing, done, error)."""
    _validate_job_id(job_id)
    try:
        status = jobs.read_status(job_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Trabajo no encontrado.") from exc

    video_url: str | None = None
    video_size_bytes: int | None = None
    if status.get("status") == "done" and status.get("video"):
        video_path = _resolve_job_video(job_id, str(status["video"]))
        if video_path.is_file():
            video_url = f"/api/jobs/{job_id}/video"
            video_size_bytes = video_path.stat().st_size

    return {
        "job_id": status["id"],
        "status": status["status"],
        "error": status.get("error"),
        "video": status.get("video"),
        "video_url": video_url,
        "video_size_bytes": video_size_bytes,
        "file_count": len(status.get("files", [])),
        "created_at": status.get("created_at"),
        "updated_at": status.get("updated_at"),
    }


@app.get(
    "/api/jobs/{job_id}/video",
    tags=["trabajos"],
)
@app.get(
    "/api/v1/jobs/{job_id}/video",
    tags=["trabajos"],
)
def download_job_video(
    job_id: str,
    download: bool = Query(False),
    _authorized: None = Depends(require_api_key),
) -> FileResponse:
    """Sirve el video generado en línea o como descarga adjunta."""
    _validate_job_id(job_id)
    try:
        status = jobs.read_status(job_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Trabajo no encontrado.") from exc

    if status.get("status") != "done" or not status.get("video"):
        raise HTTPException(
            status_code=409,
            detail="El video aún no está listo para descargarse.",
        )

    video_path = _resolve_job_video(job_id, str(status["video"]))
    if not video_path.is_file():
        raise HTTPException(
            status_code=404,
            detail="El archivo de video generado no se encuentra disponible.",
        )

    if download:
        return FileResponse(
            path=video_path,
            media_type="video/mp4",
            filename=f"observa1-{job_id[:8]}.mp4",
        )
    return FileResponse(path=video_path, media_type="video/mp4")


def _validate_job_id(job_id: str) -> None:
    """Verifica que job_id sea un UUID v4 válido para evitar path traversal."""
    try:
        parsed = uuid.UUID(job_id, version=4)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="Trabajo no encontrado.") from exc
    if str(parsed) != job_id:
        raise HTTPException(status_code=404, detail="Trabajo no encontrado.")


def _resolve_job_video(job_id: str, filename: str) -> Path:
    """Resuelve de forma segura la ruta del video dentro de la carpeta del job."""
    jdir = jobs.job_dir(job_id).resolve()
    candidate = (jdir / Path(filename).name).resolve()
    if not candidate.is_relative_to(jdir):
        raise HTTPException(status_code=404, detail="Archivo inválido.")
    return candidate


def _safe_label(raw_name: str | None) -> str:
    """Extrae solo el nombre base para mostrar errores al usuario, nunca para rutas."""
    if not raw_name:
        return "archivo"
    name = raw_name.replace("\\", "/").split("/")[-1].strip()
    return name or "archivo"


def _detect_real_media(header: bytes) -> tuple[str, str] | None:
    """Detecta el tipo real de archivo mediante magic bytes (CA4.4)."""
    if len(header) >= 3 and header[:3] == b"\xff\xd8\xff":
        return ("image", ".jpg")
    if len(header) >= 8 and header[:8] == b"\x89PNG\r\n\x1a\n":
        return ("image", ".png")
    if len(header) >= 12 and header[:4] == b"RIFF" and header[8:12] == b"WEBP":
        return ("image", ".webp")
    if len(header) >= 12 and header[4:8] == b"ftyp":
        brand = header[8:12]
        if brand == b"qt  ":
            return ("video", ".mov")
        return ("video", ".mp4")
    return None
