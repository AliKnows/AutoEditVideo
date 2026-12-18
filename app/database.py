"""Conexión y sesión de la base de datos de propiedades (MVP2).

Utiliza SQLAlchemy sobre SQLite por defecto para que la información de
propiedades y videos persista sin necesidad de un servidor externo. La URL
se lee de la variable de entorno ``DATABASE_URL`` (definida en
``app/config.py``).
"""

from __future__ import annotations

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from app.config import get_settings

_settings = get_settings()

engine = create_engine(
    _settings.database_url,
    connect_args={"check_same_thread": False}
    if _settings.database_url.startswith("sqlite")
    else {},
    pool_pre_ping=True,
)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


class Base(DeclarativeBase):
    """Clase base de los modelos ORM de propiedades."""


def get_db():
    """Dependencia de FastAPI que provee una sesión de BD y la cierra al salir."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db() -> None:
    """Crea todas las tablas definidas en los modelos ORM."""
    import app.models_db  # noqa: F401  asegura que los modelos estén registrados

    Base.metadata.create_all(bind=engine)
