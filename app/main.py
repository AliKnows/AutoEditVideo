"""Rutas FastAPI del MVP de video inmobiliario.

Esqueleto inicial (T1). Las rutas de trabajos se implementan en T5.
"""

from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse

STATIC_DIR = Path(__file__).parent / "static"

app = FastAPI(title="Video Inmobiliario")


@app.get("/health")
def health() -> dict:
    """Comprobación de vida del servicio."""
    return {"status": "ok"}


@app.get("/")
def index() -> FileResponse:
    """Sirve la única página HTML (mobile-first)."""
    return FileResponse(STATIC_DIR / "index.html")
