"""Endpoints de propiedades (MVP2).

Permite crear, listar (con filtros, orden y paginación) y consultar el
detalle de propiedades inmobiliarias, incluyendo sus archivos y videos
asociados. No depende de FFmpeg ni del render.
"""

from __future__ import annotations

from typing import Optional, Sequence

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app import database, repositories
from app.config import get_settings
from app.models import (
    ArchivoOut,
    ErrorResponse,
    PropiedadCreate,
    PropiedadDetalle,
    PropiedadOut,
    TrabajoVideoOut,
)
from app.models_db import Propiedad

router = APIRouter(prefix="/api/v1/propiedades", tags=["propiedades"])

MAX_FILES = get_settings().max_files
ALLOWED_TIPOS = {"casa", "departamento", "terreno", "hotel"}


@router.post(
    "/",
    response_model=PropiedadOut,
    status_code=status.HTTP_201_CREATED,
    responses={400: {"model": ErrorResponse}},
)
def crear_propiedad_endpoint(
    datos: PropiedadCreate, db: Session = Depends(database.get_db)
) -> PropiedadOut:
    """Crea una nueva propiedad inmobiliaria."""
    if datos.tipo not in ALLOWED_TIPOS:
        raise HTTPException(
            status_code=400,
            detail=(
                f"Tipo no válido '{datos.tipo}'. Use: "
                f"{', '.join(sorted(ALLOWED_TIPOS))}."
            ),
        )
    if not (60 <= datos.duracion_segundos <= 120):
        raise HTTPException(
            status_code=400,
            detail="La duración debe estar entre 60 y 120 segundos.",
        )
    obj = repositories.crear_propiedad(
        db,
        titulo=datos.titulo,
        tipo=datos.tipo,
        ubicacion=datos.ubicacion,
        telefono=datos.telefono,
        precio=datos.precio,
        asesor=datos.asesor,
        descripcion=datos.descripcion,
        detalles=datos.detalles,
        frases=datos.frases,
        duracion_segundos=datos.duracion_segundos,
    )
    return obj


@router.get(
    "/",
    response_model=list[PropiedadOut],
    responses={400: {"model": ErrorResponse}},
)
def listar_propiedades_endpoint(
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
    tipo: Optional[str] = Query(None),
    ubicacion: Optional[str] = Query(None),
    orden_por: str = Query("fecha_creacion"),
    orden_dir: str = Query("desc"),
    db: Session = Depends(database.get_db),
) -> list[PropiedadOut]:
    """Lista propiedades con filtros, orden y paginación."""
    columnas_validas = {"fecha_creacion", "titulo", "precio", "duracion_segundos"}
    if orden_por not in columnas_validas:
        raise HTTPException(
            status_code=400,
            detail=f"orden_por inválido. Use: {', '.join(sorted(columnas_validas))}.",
        )
    if orden_dir not in {"asc", "desc"}:
        raise HTTPException(
            status_code=400,
            detail="orden_dir debe ser 'asc' o 'desc'.",
        )
    return repositories.listar_propiedades(
        db,
        skip=skip,
        limit=limit,
        tipo=tipo,
        ubicacion=ubicacion,
        orden_por=orden_por,
        orden_dir=orden_dir,
    )


@router.get(
    "/{propiedad_id}",
    response_model=PropiedadDetalle,
    responses={404: {"model": ErrorResponse}},
)
def obtener_propiedad_endpoint(
    propiedad_id: str, db: Session = Depends(database.get_db)
) -> PropiedadDetalle:
    """Devuelve el detalle de una propiedad con sus archivos y videos."""
    obj = repositories.obtener_propiedad(db, propiedad_id)
    if not obj:
        raise HTTPException(status_code=404, detail="Propiedad no encontrada.")
    return obj


@router.get(
    "/{propiedad_id}/videos",
    response_model=list[TrabajoVideoOut],
    responses={404: {"model": ErrorResponse}},
)
def listar_videos_propiedad_endpoint(
    propiedad_id: str, db: Session = Depends(database.get_db)
) -> list[TrabajoVideoOut]:
    """Lista los trabajos de video vinculados a una propiedad."""
    obj = repositories.obtener_propiedad(db, propiedad_id)
    if not obj:
        raise HTTPException(status_code=404, detail="Propiedad no encontrada.")
    return repositories.listar_trabajos_por_propiedad(db, propiedad_id)
