"""Modelos ORM de la base de datos de propiedades (MVP2).

Tablas:
- ``propiedades``: datos del inmueble (título, tipo, ubicación, precio, teléfono, asesor, descripción...).
- ``archivos_propiedad``: imágenes/videos asociados a una propiedad, con orden de aparición.
- ``trabajos_video``: trabajos de render vinculados (opcionalmente) a una propiedad.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import List, Optional

from sqlalchemy import DateTime, ForeignKey, Integer, JSON, String, Text, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from app.database import Base


class Propiedad(Base):
    __tablename__ = "propiedades"

    id: Mapped[str] = mapped_column(
        String, primary_key=True, default=lambda: str(uuid.uuid4())
    )
    titulo: Mapped[str] = mapped_column(String, nullable=False)
    tipo: Mapped[str] = mapped_column(String, nullable=False)  # casa / departamento / terreno / hotel
    ubicacion: Mapped[str] = mapped_column(String, nullable=False)
    precio: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    telefono: Mapped[str] = mapped_column(String, nullable=False)
    asesor: Mapped[str] = mapped_column(
        String, nullable=False, default="Grima Romero Agente"
    )
    descripcion: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    detalles: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    frases: Mapped[Optional[list[str]]] = mapped_column(JSON, nullable=True)
    duracion_segundos: Mapped[int] = mapped_column(Integer, nullable=False, default=60)
    fecha_creacion: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )
    fecha_actualizacion: Mapped[datetime] = mapped_column(
        DateTime,
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )

    archivos: Mapped[List["ArchivoPropiedad"]] = relationship(
        back_populates="propiedad",
        cascade="all, delete-orphan",
        order_by="ArchivoPropiedad.orden",
    )
    trabajos: Mapped[List["TrabajoVideo"]] = relationship(
        back_populates="propiedad",
        cascade="all, delete-orphan",
    )


class ArchivoPropiedad(Base):
    __tablename__ = "archivos_propiedad"

    id: Mapped[str] = mapped_column(
        String, primary_key=True, default=lambda: str(uuid.uuid4())
    )
    propiedad_id: Mapped[str] = mapped_column(
        ForeignKey("propiedades.id", ondelete="CASCADE"), nullable=False
    )
    nombre_servidor: Mapped[str] = mapped_column(String, nullable=False)
    tipo: Mapped[str] = mapped_column(String, nullable=False)  # image / video
    orden: Mapped[int] = mapped_column(Integer, nullable=False)
    ruta_archivo: Mapped[str] = mapped_column(String, nullable=False)

    propiedad: Mapped["Propiedad"] = relationship(back_populates="archivos")


class TrabajoVideo(Base):
    __tablename__ = "trabajos_video"

    id: Mapped[str] = mapped_column(String, primary_key=True)  # job_id (uuid)
    propiedad_id: Mapped[Optional[str]] = mapped_column(
        ForeignKey("propiedades.id", ondelete="SET NULL"), nullable=True
    )
    estado: Mapped[str] = mapped_column(String, nullable=False, default="queued")
    ruta_video: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    duracion_segundos: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    fecha_creacion: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )

    propiedad: Mapped[Optional["Propiedad"]] = relationship(
        back_populates="trabajos"
    )
