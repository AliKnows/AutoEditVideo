"""Capa de acceso a datos (Repository) para propiedades, archivos y trabajos.

Cada función recibe una sesión de SQLAlchemy y encapsula una consulta o
transacción. No conoce FastAPI ni HTTP, solo el modelo ORM.
"""

from __future__ import annotations

from typing import Optional, Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models_db import ArchivoPropiedad, Propiedad, TrabajoVideo


# ---------------------------------------------------------------------------
# Propiedades
# ---------------------------------------------------------------------------

def crear_propiedad(
    db: Session,
    *,
    titulo: str,
    tipo: str,
    ubicacion: str,
    telefono: str,
    precio: Optional[str] = None,
    asesor: str = "Grima Romero Agente",
    descripcion: Optional[str] = None,
    detalles: Optional[str] = None,
    frases: Optional[Sequence[str]] = None,
    duracion_segundos: int = 60,
) -> Propiedad:
    db_obj = Propiedad(
        titulo=titulo,
        tipo=tipo,
        ubicacion=ubicacion,
        precio=precio,
        telefono=telefono,
        asesor=asesor,
        descripcion=descripcion,
        detalles=detalles,
        frases=list(frases or []),
        duracion_segundos=duracion_segundos,
    )
    db.add(db_obj)
    db.commit()
    db.refresh(db_obj)
    return db_obj


def obtener_propiedad(db: Session, propiedad_id: str) -> Optional[Propiedad]:
    return db.get(Propiedad, propiedad_id)


def listar_propiedades(
    db: Session,
    *,
    skip: int = 0,
    limit: int = 50,
    tipo: Optional[str] = None,
    ubicacion: Optional[str] = None,
    orden_por: str = "fecha_creacion",
    orden_dir: str = "desc",
) -> list[Propiedad]:
    stmt = select(Propiedad)

    if tipo:
        stmt = stmt.where(Propiedad.tipo == tipo)
    if ubicacion:
        stmt = stmt.where(Propiedad.ubicacion.ilike(f"%{ubicacion}%"))

    columna_orden = getattr(Propiedad, orden_por, Propiedad.fecha_creacion)
    if orden_dir == "asc":
        stmt = stmt.order_by(columna_orden.asc())
    else:
        stmt = stmt.order_by(columna_orden.desc())

    stmt = stmt.offset(skip).limit(limit)
    return list(db.execute(stmt).scalars().all())


def actualizar_propiedad(
    db: Session, propiedad_id: str, **campos
) -> Optional[Propiedad]:
    db_obj = obtener_propiedad(db, propiedad_id)
    if not db_obj:
        return None
    for clave, valor in campos.items():
        if hasattr(db_obj, clave) and valor is not None:
            setattr(db_obj, clave, valor)
    db.add(db_obj)
    db.commit()
    db.refresh(db_obj)
    return db_obj


def eliminar_propiedad(db: Session, propiedad_id: str) -> bool:
    db_obj = obtener_propiedad(db, propiedad_id)
    if not db_obj:
        return False
    db.delete(db_obj)
    db.commit()
    return True


# ---------------------------------------------------------------------------
# Archivos de propiedad
# ---------------------------------------------------------------------------

def agregar_archivo_propiedad(
    db: Session,
    *,
    propiedad_id: str,
    nombre_servidor: str,
    tipo: str,
    orden: int,
    ruta_archivo: str,
) -> ArchivoPropiedad:
    db_obj = ArchivoPropiedad(
        propiedad_id=propiedad_id,
        nombre_servidor=nombre_servidor,
        tipo=tipo,
        orden=orden,
        ruta_archivo=ruta_archivo,
    )
    db.add(db_obj)
    db.commit()
    db.refresh(db_obj)
    return db_obj


def listar_archivos_propiedad(
    db: Session, propiedad_id: str
) -> list[ArchivoPropiedad]:
    stmt = (
        select(ArchivoPropiedad)
        .where(ArchivoPropiedad.propiedad_id == propiedad_id)
        .order_by(ArchivoPropiedad.orden)
    )
    return list(db.execute(stmt).scalars().all())


# ---------------------------------------------------------------------------
# Trabajos de video
# ---------------------------------------------------------------------------

def crear_trabajo_video(
    db: Session,
    *,
    job_id: str,
    propiedad_id: Optional[str] = None,
    estado: str = "queued",
    duracion_segundos: Optional[int] = None,
) -> TrabajoVideo:
    db_obj = TrabajoVideo(
        id=job_id,
        propiedad_id=propiedad_id,
        estado=estado,
        duracion_segundos=duracion_segundos,
    )
    db.add(db_obj)
    db.commit()
    db.refresh(db_obj)
    return db_obj


def actualizar_trabajo_video(
    db: Session,
    job_id: str,
    *,
    estado: Optional[str] = None,
    ruta_video: Optional[str] = None,
    duracion_segundos: Optional[int] = None,
) -> Optional[TrabajoVideo]:
    db_obj = db.get(TrabajoVideo, job_id)
    if not db_obj:
        return None
    if estado is not None:
        db_obj.estado = estado
    if ruta_video is not None:
        db_obj.ruta_video = ruta_video
    if duracion_segundos is not None:
        db_obj.duracion_segundos = duracion_segundos
    db.add(db_obj)
    db.commit()
    db.refresh(db_obj)
    return db_obj


def obtener_trabajo_video(db: Session, job_id: str) -> Optional[TrabajoVideo]:
    return db.get(TrabajoVideo, job_id)


def listar_trabajos_por_propiedad(
    db: Session, propiedad_id: str
) -> list[TrabajoVideo]:
    stmt = (
        select(TrabajoVideo)
        .where(TrabajoVideo.propiedad_id == propiedad_id)
        .order_by(TrabajoVideo.fecha_creacion.desc())
    )
    return list(db.execute(stmt).scalars().all())
