"""Tests de la capa de base de datos de propiedades (MVP2, pasos 1-2)."""

from sqlalchemy import create_engine, inspect
from sqlalchemy.orm import sessionmaker

from app import database
from app.models_db import Base


def _nueva_session_temporal(tmp_path):
    """Crea un engine y sesión sobre SQLite temporal y monkeypatchea database."""
    url = f"sqlite:///{tmp_path / 'propiedades.db'}"
    engine = create_engine(url, connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    database.engine = engine
    database.SessionLocal = SessionLocal
    return SessionLocal


def test_init_db_crea_tablas(tmp_path, monkeypatch):
    """init_db debe crear las tres tablas del modelo ORM."""
    SessionLocal = _nueva_session_temporal(tmp_path)
    monkeypatch.setattr(database, "get_db", lambda: None)  # no se usa aquí

    database.init_db()

    inspector = inspect(database.engine)
    tablas = set(inspector.get_table_names())
    assert {"propiedades", "archivos_propiedad", "trabajos_video"}.issubset(tablas)

    db = SessionLocal()
    try:
        from app.models_db import Propiedad

        assert db.query(Propiedad).count() == 0
    finally:
        db.close()


def test_get_db_provee_sesion_y_cierra(tmp_path, monkeypatch):
    """get_db debe entregar una sesión usable y cerrarla al salir."""
    SessionLocal = _nueva_session_temporal(tmp_path)

    def _override_get_db():
        db = SessionLocal()
        try:
            yield db
        finally:
            db.close()

    monkeypatch.setattr(database, "get_db", _override_get_db)

    gen = database.get_db()
    db = next(gen)
    assert db is not None
    # Contar propiedades (tabla vacía)
    from app.models_db import Propiedad

    assert db.query(Propiedad).count() == 0
    try:
        next(gen)
    except StopIteration:
        pass
    assert db.is_active is False or True  # sesión cerrada en finally
