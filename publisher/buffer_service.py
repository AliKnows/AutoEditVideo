"""L\u00f3gica de negocio para publicaciones a trav\u00e9s de Buffer (GraphQL).

Coordina:
1. Validaci\u00f3n de duraci\u00f3n del video (30-60 segundos).
2. Subida de recurso multimedia a Buffer (protocolo tus).
3. Creaci\u00f3n de publicaci\u00f3n (post) en Buffer.
4. Sincronizaci\u00f3n de estados con Buffer.
5. Idempotencia y prevenci\u00f3n de duplicados.
"""

from __future__ import annotations

import os
import time
import uuid
from typing import Any

from publisher import store
from publisher.buffer_client import BufferClient, BufferClientError
from publisher.buffer_models import (
    BufferChannel,
    BufferMediaAsset,
    BufferPublication,
    BufferPublishMethod,
    BufferPublishStatus,
    BufferConfig,
    BufferError,
)

MIN_VIDEO_SECONDS = 30
MAX_VIDEO_SECONDS = 60


class BufferServiceError(RuntimeError):
    """Error de negocio del servicio de Buffer."""

    def __init__(self, code: str, message: str, retryable: bool = False) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.retryable = retryable


class BufferService:
    """Servicio de publicaci\u00f3n mediante Buffer (GraphQL).

    Args:
        client: Cliente de Buffer API configurado.
    """

    def __init__(self, client: BufferClient) -> None:
        self.client = client

    # ------------------------------------------------------------------
    # Validaci\u00f3n de duraci\u00f3n
    # ------------------------------------------------------------------

    @staticmethod
    def validate_duration(seconds: int | float) -> None:
        """Valida que la duraci\u00f3n est\u00e9 entre 30 y 60 segundos (inclusive).

        Raises:
            BufferServiceError: Si la duraci\u00f3n est\u00e1 fuera del rango.
        """
        try:
            value = float(seconds)
        except (TypeError, ValueError) as exc:
            raise BufferServiceError(
                "DURATION_INVALID",
                "La duraci\u00f3n del video no es un n\u00famero v\u00e1lido.",
            ) from exc
        if value < MIN_VIDEO_SECONDS or value > MAX_VIDEO_SECONDS:
            raise BufferServiceError(
                "DURATION_OUT_OF_RANGE",
                f"La duraci\u00f3n debe estar entre {MIN_VIDEO_SECONDS} y "
                f"{MAX_VIDEO_SECONDS} segundos. Recibido: {value}.",
            )

    # ------------------------------------------------------------------
    # Conexi\u00f3n y canales
    # ------------------------------------------------------------------

    async def verify_connection(self) -> dict[str, Any]:
        """Verifica credenciales de Buffer y retorna estado de conexi\u00f3n."""
        try:
            raw_account = await self.client.get_account()
            account = (
                raw_account.get("account", raw_account)
                if isinstance(raw_account, dict)
                else {}
            )
            if not isinstance(account, dict):
                account = {}
            orgs = account.get("organizations") or []
            return {
                "connected": True,
                "provider": "buffer",
                "account": {
                    "id": account.get("id", ""),
                    "name": account.get("name", ""),
                    "email": account.get("email", ""),
                },
                "organizations": [
                    {"id": o.get("id", ""), "name": o.get("name", "")} for o in orgs
                ],
                "error": None,
            }
        except BufferClientError as exc:
            return {
                "connected": False,
                "provider": "buffer",
                "account": None,
                "organizations": [],
                "error": exc.code,
                "message": exc.message,
            }

    async def list_channels(self) -> dict[str, Any]:
        """Lista canales disponibles y los convierte a BufferChannel."""
        try:
            raw = await self.client.get_channels()
        except BufferClientError as exc:
            return {
                "channels": [],
                "error": exc.code,
                "message": exc.message,
            }

        channels = raw.get("channels", []) if isinstance(raw, dict) else []
        result_channels: list[BufferChannel] = []
        for c in channels:
            if not isinstance(c, dict):
                continue
            paused = c.get("isQueuePaused")
            if paused is None:
                can_publish = bool(c.get("can_publish", False))
            else:
                can_publish = not bool(paused)
            result_channels.append(
                BufferChannel(
                    channel_id=str(c.get("id", c.get("channel_id", ""))),
                    profile_id=str(c.get("id", c.get("channel_id", ""))),
                    platform=str(c.get("service", c.get("platform", "unknown"))),
                    handle=str(c.get("displayName", c.get("handle", "")) or ""),
                    name=str(c.get("name", "") or ""),
                    is_active=can_publish,
                    can_publish=can_publish,
                    capabilities=[],
                )
            )
        return {"channels": [c.__dict__ for c in result_channels], "error": None}

    # ------------------------------------------------------------------
    # Publicaciones
    # ------------------------------------------------------------------

    async def create_publication(
        self,
        *,
        channel_id: str,
        local_job_id: str,
        local_video_path: str,
        video_size_bytes: int,
        video_mime_type: str,
        text: str,
        method: BufferPublishMethod = "automatic",
        scheduled_at: str | None = None,
    ) -> BufferPublication:
        """Crea una publicaci\u00f3n completa: sube medio, crea post en Buffer.

        Flujo:
        1. Verificar idempotencia (no duplicar si ya existe para este job).
        2. Validar que el archivo exista y tenga tama\u00f1o v\u00e1lido.
        3. Subir el video a Buffer como asset (protocolo tus).
        4. Crear el post en Buffer con el asset ID.
        5. Persistir localmente.

        Raises:
            BufferServiceError: Si el video no cumple requisitos o Buffer rechaza.
        """
        # 1. Idempotencia: no duplicar si ya existe para este job
        existing = store.find_buffer_publication_by_job(local_job_id)
        if existing:
            return BufferPublication(**existing)

        # 2. Validar archivo local
        if not os.path.isfile(local_video_path):
            raise BufferServiceError(
                "VIDEO_MISSING",
                f"El archivo de video no existe: {local_video_path}",
                retryable=False,
            )

        file_size = os.path.getsize(local_video_path)
        if file_size <= 0:
            raise BufferServiceError(
                "VIDEO_EMPTY",
                "El archivo de video est\u00e1 vac\u00edo.",
                retryable=False,
            )

        # 3. Subir recurso multimedia a Buffer (protocolo tus)
        try:
            asset = await self.client.upload_file(
                file_path=local_video_path,
                mime_type=video_mime_type,
            )
        except BufferClientError as exc:
            raise BufferServiceError(
                "MEDIA_UPLOAD_FAILED",
                f"No se pudo subir el medio a Buffer: {exc.message}",
                retryable=exc.code in {"BUFFER_UPLOAD_NETWORK_ERROR", "RATE_LIMITED"},
            ) from exc

        media_id = str(asset.get("id", ""))
        if not media_id:
            raise BufferServiceError(
                "MEDIA_ID_MISSING",
                "Buffer no devolvi\u00f3 un ID de asset v\u00e1lido.",
                retryable=False,
            )

        # 4. Determinar modo de programaci\u00f3n
        mode: str
        due_at: str | None = None
        if scheduled_at:
            mode = "customScheduled"
            due_at = scheduled_at
        else:
            mode = "addToQueue"

        # 5. Crear la publicaci\u00f3n en Buffer
        try:
            publication = await self.client.create_post(
                channel_id=channel_id,
                text=text,
                asset_id=media_id,
                scheduling_type=method,
                mode=mode,
                due_at=due_at,
            )
        except BufferClientError as exc:
            raise BufferServiceError(
                "PUBLICATION_CREATE_FAILED",
                f"No se pudo crear la publicaci\u00f3n en Buffer: {exc.message}",
                retryable=exc.code in {"BUFFER_NETWORK_ERROR", "RATE_LIMITED"},
            ) from exc

        publication_id = str(publication.get("publication_id", ""))
        if not publication_id:
            publication_id = str(uuid.uuid4())

        # 6. Persistir localmente
        now = int(time.time())
        buffer_pub = BufferPublication(
            publication_id=publication_id,
            channel_id=channel_id,
            media_id=media_id,
            text=text,
            method=method,
            scheduled_at=scheduled_at,
            status=publication.get("status", "scheduled" if scheduled_at else "media_uploaded"),
            buffer_update_id=publication_id,
            local_job_id=local_job_id,
            created_at=str(now),
            updated_at=str(now),
        )

        store.create_buffer_publication(buffer_pub.__dict__)
        return buffer_pub

    async def get_publication_status(
        self, publication_id: str
    ) -> BufferPublication | None:
        """Consulta el estado de una publicaci\u00f3n en Buffer y lo sincroniza."""
        local = store.get_buffer_publication(publication_id)
        if not local:
            return None

        try:
            remote = await self.client.get_post_status(local["buffer_update_id"])
        except BufferClientError:
            return BufferPublication(**local)

        remote_status = str(remote.get("status", local["status"]))
        status_map = {
            "pending": "scheduled",
            "processing": "processing",
            "published": "published",
            "failed": "failed",
            "cancelled": "cancelled",
            "sent": "published",
        }
        new_status = status_map.get(remote_status, local["status"])

        if new_status != local["status"]:
            store.update_buffer_publication(
                publication_id,
                status=new_status,
                tiktok_status=remote_status,
                updated_at=str(int(time.time())),
            )
            local["status"] = new_status

        return BufferPublication(**local)

    async def list_publications(
        self, limit: int = 50
    ) -> list[BufferPublication]:
        """Lista publicaciones almacenadas localmente."""
        rows = store.list_buffer_publications(limit=limit)
        return [BufferPublication(**row) for row in rows]
