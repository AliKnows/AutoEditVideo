"""Contratos Pydantic publicos del monolito.

Estos modelos describen la superficie REST y permiten que FastAPI genere
documentacion OpenAPI estable.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel


class ConfigResponse(BaseModel):
    max_files: int
    max_file_mb: int
    accepted_extensions: list[str]
    marketing_phrases: list[str]
    ai: dict[str, object]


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
