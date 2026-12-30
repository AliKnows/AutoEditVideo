"""Modelos de datos para publicaciones a través de Buffer.

Estos modelos representan la relación entre un video generado localmente,
el recurso multimedia subido a Buffer y la publicaci\u00f3n creada en un canal
de Buffer (TikTok u otra red social soportada).

No contienen secretos ni credenciales.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal


BufferPublishMethod = Literal["automatic", "notification"]


BufferPublishStatus = Literal[
    "draft",
    "media_uploading",
    "media_uploaded",
    "scheduled",
    "processing",
    "published",
    "failed",
    "cancelled",
]


def is_valid_buffer_status(value: str) -> bool:
    """Verifica que un string sea un estado de Buffer válido."""
    return value in {
        "draft",
        "media_uploading",
        "media_uploaded",
        "scheduled",
        "processing",
        "published",
        "failed",
        "cancelled",
    }


@dataclass
class BufferChannel:
    """Canal de Buffer conectado (ej. TikTok)."""

    channel_id: str
    profile_id: str | None
    platform: str  # ej. "tiktok"
    handle: str | None
    name: str | None
    is_active: bool = False
    can_publish: bool = False
    capabilities: list[str] = field(default_factory=list)


@dataclass
class BufferMediaAsset:
    """Recurso multimedia subido a Buffer."""

    media_id: str
    upload_url: str | None
    size_bytes: int
    mime_type: str
    status: str
    created_at: str
    local_path: str | None = None


@dataclass
class BufferPublication:
    """Publicaci\u00f3n creada en Buffer."""

    publication_id: str
    channel_id: str
    media_id: str
    text: str
    method: BufferPublishMethod
    scheduled_at: str | None
    status: str = "draft"
    buffer_update_id: str | None = None
    error: str | None = None
    tiktok_status: str | None = None
    created_at: str = ""
    updated_at: str = ""
    local_job_id: str | None = None


@dataclass
class BufferConfig:
    """Configuraci\u00f3n de conexi\u00f3n con Buffer."""

    api_key: str
    base_url: str = "https://api.bufferapp.com/1"
    organization_id: str | None = None


@dataclass
class BufferError:
    """Error estructurado devuelto por Buffer o por la validaci\u00f3n local."""

    code: str
    message: str
    retryable: bool = False
    details: dict[str, Any] | None = None
