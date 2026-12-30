"""Configuracion compartida de la aplicacion.

Lee las variables de entorno en un unico modulo para que API, jobs y render
puedan usar el mismo contrato sin acoplarse a rutas absolutas locales.
"""

from __future__ import annotations

import os
from dataclasses import dataclass


def _positive_int(name: str, default: int) -> int:
    try:
        value = int(os.environ.get(name, str(default)).strip())
        return value if value > 0 else default
    except (AttributeError, ValueError):
        return default


@dataclass(frozen=True)
class Settings:
    jobs_dir: str
    max_files: int
    max_file_mb: int
    font_file: str
    database_url: str
    api_key: str
    cors_origins: tuple[str, ...]
    environment: str
    publisher_base_url: str
    publisher_api_key: str
    publisher_ui_password: str
    publisher_ui_session_secret: str


def get_settings() -> Settings:
    """Construye una instantanea fresca para respetar cambios por entorno."""
    return Settings(
        jobs_dir=os.environ.get("JOBS_DIR", "data/jobs"),
        max_files=_positive_int("MAX_FILES", 20),
        max_file_mb=_positive_int("MAX_FILE_MB", 100),
        font_file=os.environ.get(
            "FONT_FILE",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        ),
        database_url=os.environ.get(
            "DATABASE_URL", "sqlite:///./data/properties.db"
        ),
        api_key=os.environ.get("OBSERVA1_API_KEY", "").strip(),
        cors_origins=tuple(
            origin.strip()
            for origin in os.environ.get("CORS_ORIGINS", "").split(",")
            if origin.strip()
        ),
        environment=os.environ.get("ENVIRONMENT", "development").strip().lower(),
        publisher_base_url=os.environ.get("PUBLISHER_BASE_URL", "").strip(),
        publisher_api_key=os.environ.get("PUBLISHER_API_KEY", "").strip(),
        publisher_ui_password=os.environ.get("PUBLISHER_UI_PASSWORD", ""),
        publisher_ui_session_secret=os.environ.get("PUBLISHER_UI_SESSION_SECRET", ""),
    )
