"""Contratos Pydantic publicos del monolito.

Estos modelos describen la superficie REST y permiten que FastAPI genere
documentacion OpenAPI estable.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal, Optional, Sequence

from pydantic import BaseModel, ConfigDict


class ConfigResponse(BaseModel):
    max_files: int
    max_file_mb: int
    accepted_extensions: list[str]
    marketing_phrases: list[str]
    ai: dict[str, object]
    auth_required: bool = False


class JobCreatedResponse(BaseModel):
    job_id: str
    status: Literal["queued"]


class JobStatusResponse(BaseModel):
    job_id: str
    status: Literal["queued", "processing", "done", "error"]
    error: str | None = None
    video: str | None = None
    video_url: str | None = None
    video_size_bytes: int | None = None
    file_count: int
    created_at: str | None = None
    updated_at: str | None = None


class HealthResponse(BaseModel):
    status: Literal["ok"]


class ErrorResponse(BaseModel):
    detail: str


# --- Esquemas de propiedades (MVP2) ---


class PropiedadBase(BaseModel):
    titulo: str
    tipo: str  # casa / departamento / terreno / hotel
    ubicacion: str
    precio: Optional[str] = None
    telefono: str
    asesor: str = "Grima Romero Agente"
    descripcion: Optional[str] = None
    detalles: Optional[str] = None
    frases: Optional[Sequence[str]] = None
    duracion_segundos: int = 60


class PropiedadCreate(PropiedadBase):
    pass


class PropiedadOut(PropiedadBase):
    id: str
    fecha_creacion: datetime
    fecha_actualizacion: datetime

    model_config = ConfigDict(from_attributes=True)


class PropiedadDetalle(PropiedadOut):
    archivos: list["ArchivoOut"] = []
    trabajos: list["TrabajoVideoOut"] = []


class ArchivoOut(BaseModel):
    id: str
    nombre_servidor: str
    tipo: str  # image / video
    orden: int
    ruta_archivo: str

    model_config = ConfigDict(from_attributes=True)


class TrabajoVideoOut(BaseModel):
    id: str
    propiedad_id: Optional[str]
    estado: str
    ruta_video: Optional[str]
    duracion_segundos: Optional[int]
    fecha_creacion: datetime

    model_config = ConfigDict(from_attributes=True)


PropiedadDetalle.model_rebuild()
