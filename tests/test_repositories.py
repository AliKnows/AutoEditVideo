"""Tests de la capa Repository para propiedades, archivos y trabajos (MVP2)."""

from app import database
from app.models_db import Base, Propiedad
from app import repositories


def _setup_db(tmp_path, monkeypatch):
    """Motor temporal, tablas creadas y database monkeypatcheado."""
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    url = f"sqlite:///{tmp_path / 'repos.db'}"
    engine = create_engine(url, connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(bind=engine)
    database.engine = engine
    database.SessionLocal = SessionLocal
    return SessionLocal


def test_crear_y_obtener_propiedad(tmp_path, monkeypatch):
    SessionLocal = _setup_db(tmp_path, monkeypatch)
    db = SessionLocal()
    try:
        prop = repositories.crear_propiedad(
            db,
            titulo="Venta de casa",
            tipo="casa",
            ubicacion="Colonia Centro",
            telefono="+52 55 1234 5678",
            precio="$250,000",
            asesor="Grima Romero Agente",
            descripcion="Casa amplia con jardín.",
            detalles="3 recámaras, 2 baños.",
            frases=["Oportunidad única"],
            duracion_segundos=90,
        )
        assert prop.id is not None
        assert prop.titulo == "Venta de casa"
        assert prop.tipo == "casa"
        assert prop.duracion_segundos == 90

        obtenida = repositories.obtener_propiedad(db, prop.id)
        assert obtenida is not None
        assert obtenida.titulo == "Venta de casa"
        assert obtenida.telefono == "+52 55 1234 5678"
    finally:
        db.close()


def test_listar_propiedades_filtro_tipo_y_ubicacion(tmp_path, monkeypatch):
    SessionLocal = _setup_db(tmp_path, monkeypatch)
    db = SessionLocal()
    try:
        repositories.crear_propiedad(
            db, titulo="Casa A", tipo="casa", ubicacion="Colonia Centro",
            telefono="111", precio="$100", duracion_segundos=60,
        )
        repositories.crear_propiedad(
            db, titulo="Departamento B", tipo="departamento", ubicacion="Zona Norte",
            telefono="222", precio="$200", duracion_segundos=60,
        )
        repositories.crear_propiedad(
            db, titulo="Casa C", tipo="casa", ubicacion="Colonia Centro",
            telefono="333", precio="$300", duracion_segundos=60,
        )

        casas = repositories.listar_propiedades(db, tipo="casa")
        assert len(casas) == 2

        centro = repositories.listar_propiedades(db, ubicacion="Centro")
        assert len(centro) == 2

        todos = repositories.listar_propiedades(db)
        assert len(todos) == 3
    finally:
        db.close()


def test_listar_propiedades_paginacion_y_orden(tmp_path, monkeypatch):
    SessionLocal = _setup_db(tmp_path, monkeypatch)
    db = SessionLocal()
    try:
        for i in range(5):
            repositories.crear_propiedad(
                db, titulo=f"Prop {i}", tipo="casa", ubicacion="Ubi",
                telefono=str(i), precio=str(i * 100), duracion_segundos=60,
            )

        primera = repositories.listar_propiedades(db, skip=0, limit=2)
        assert len(primera) == 2

        segunda = repositories.listar_propiedades(db, skip=2, limit=2)
        ids_primera = {p.id for p in primera}
        ids_segunda = {p.id for p in segunda}
        assert ids_primera.isdisjoint(ids_segunda)

        asc = repositories.listar_propiedades(db, orden_por="titulo", orden_dir="asc")
        titulos = [p.titulo for p in asc]
        assert titulos == sorted(titulos)
    finally:
        db.close()


def test_eliminar_propiedad(tmp_path, monkeypatch):
    SessionLocal = _setup_db(tmp_path, monkeypatch)
    db = SessionLocal()
    try:
        prop = repositories.crear_propiedad(
            db, titulo="A eliminar", tipo="terreno", ubicacion="X",
            telefono="999", duracion_segundos=60,
        )
        assert repositories.eliminar_propiedad(db, prop.id) is True
        assert repositories.obtener_propiedad(db, prop.id) is None
        assert repositories.eliminar_propiedad(db, prop.id) is False
    finally:
        db.close()


def test_archivos_y_trabajos_vinculados_a_propiedad(tmp_path, monkeypatch):
    SessionLocal = _setup_db(tmp_path, monkeypatch)
    db = SessionLocal()
    try:
        prop = repositories.crear_propiedad(
            db, titulo="Con archivos", tipo="casa", ubicacion="Ubi",
            telefono="555", duracion_segundos=60,
        )

        arc = repositories.agregar_archivo_propiedad(
            db, propiedad_id=prop.id, nombre_servidor="000_abc.jpg",
            tipo="image", orden=0, ruta_archivo="/data/jobs/x/input/000_abc.jpg",
        )
        assert arc.propiedad_id == prop.id

        trab = repositories.crear_trabajo_video(
            db, job_id="job-123", propiedad_id=prop.id,
            estado="queued", duracion_segundos=60,
        )
        assert trab.propiedad_id == prop.id

        archivos = repositories.listar_archivos_propiedad(db, prop.id)
        assert len(archivos) == 1
        assert archivos[0].tipo == "image"

        trabajos = repositories.listar_trabajos_por_propiedad(db, prop.id)
        assert len(trabajos) == 1
        assert trabajos[0].estado == "queued"

        # Actualizar trabajo a done
        actualizado = repositories.actualizar_trabajo_video(
            db, "job-123", estado="done", ruta_video="video.mp4",
        )
        assert actualizado.estado == "done"
        assert actualizado.ruta_video == "video.mp4"
    finally:
        db.close()
