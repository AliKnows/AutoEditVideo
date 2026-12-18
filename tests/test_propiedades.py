"""Tests de los endpoints de propiedades (MVP2, paso 3)."""

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import database, main
from app.models_db import Base


def _client_con_db_temporal(tmp_path):
    """Configura TestClient con una BD de propiedades temporal y aislada."""
    url = f"sqlite:///{tmp_path / 'api_propiedades.db'}"
    engine = create_engine(url, connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    def override_get_db():
        db = SessionLocal()
        try:
            yield db
        finally:
            db.close()

    main.app.dependency_overrides[database.get_db] = override_get_db
    return TestClient(main.app), SessionLocal


def test_crear_propiedad_endpoint(tmp_path):
    client, _ = _client_con_db_temporal(tmp_path)

    resp = client.post(
        "/api/v1/propiedades",
        json={
            "titulo": "Venta de casa",
            "tipo": "casa",
            "ubicacion": "Colonia Centro",
            "telefono": "+52 55 1234 5678",
            "precio": "$250,000",
            "asesor": "Grima Romero Agente",
            "descripcion": "Casa amplia con jardín.",
            "detalles": "3 recámaras, 2 baños.",
            "frases": ["Oportunidad única"],
            "duracion_segundos": 90,
        },
    )
    assert resp.status_code == 201, resp.text
    data = resp.json()
    assert data["titulo"] == "Venta de casa"
    assert data["tipo"] == "casa"
    assert data["id"] is not None
    assert "fecha_creacion" in data


def test_crear_propiedad_tipo_invalido(tmp_path):
    client, _ = _client_con_db_temporal(tmp_path)

    resp = client.post(
        "/api/v1/propiedades",
        json={
            "titulo": "X",
            "tipo": "castillo",
            "ubicacion": "Ubi",
            "telefono": "111",
            "duracion_segundos": 60,
        },
    )
    assert resp.status_code == 400
    assert "Tipo no válido" in resp.json()["detail"]


def test_crear_propiedad_duracion_fuera_de_rango(tmp_path):
    client, _ = _client_con_db_temporal(tmp_path)

    resp = client.post(
        "/api/v1/propiedades",
        json={
            "titulo": "X",
            "tipo": "casa",
            "ubicacion": "Ubi",
            "telefono": "111",
            "duracion_segundos": 150,
        },
    )
    assert resp.status_code == 400
    assert "entre 60 y 120 segundos" in resp.json()["detail"]


def test_listar_propiedades_con_filtros_y_orden(tmp_path):
    client, _ = _client_con_db_temporal(tmp_path)

    client.post("/api/v1/propiedades", json={
        "titulo": "Casa A", "tipo": "casa", "ubicacion": "Colonia Centro",
        "telefono": "111", "duracion_segundos": 60,
    })
    client.post("/api/v1/propiedades", json={
        "titulo": "Departamento B", "tipo": "departamento", "ubicacion": "Zona Norte",
        "telefono": "222", "duracion_segundos": 60,
    })
    client.post("/api/v1/propiedades", json={
        "titulo": "Casa C", "tipo": "casa", "ubicacion": "Colonia Centro",
        "telefono": "333", "duracion_segundos": 60,
    })

    resp = client.get("/api/v1/propiedades?tipo=casa")
    assert resp.status_code == 200
    assert len(resp.json()) == 2

    resp = client.get("/api/v1/propiedades?ubicacion=Centro")
    assert resp.status_code == 200
    assert len(resp.json()) == 2

    resp = client.get("/api/v1/propiedades?orden_por=titulo&orden_dir=asc")
    assert resp.status_code  == 200
    titulos = [p["titulo"] for p in resp.json()]
    assert titulos == sorted(titulos)

    resp = client.get("/api/v1/propiedades?skip=0&limit=1")
    assert resp.status_code == 200
    assert len(resp.json()) == 1


def test_obtener_propiedad_detalle_y_404(tmp_path):
    client, _ = _client_con_db_temporal(tmp_path)

    creado = client.post("/api/v1/propiedades", json={
        "titulo": "Detalle", "tipo": "terreno", "ubicacion": "Ubi",
        "telefono": "555", "duracion_segundos": 60,
    })
    pid = creado.json()["id"]

    resp = client.get(f"/api/v1/propiedades/{pid}")
    assert resp.status_code == 200
    data = resp.json()
    assert data["titulo"] == "Detalle"
    assert data["archivos"] == []
    assert data["trabajos"] == []

    resp = client.get("/api/v1/propiedades/no-existe-uuid")
    assert resp.status_code == 404


def test_orden_por_invalido_devuelve_400(tmp_path):
    client, _ = _client_con_db_temporal(tmp_path)

    resp = client.get("/api/v1/propiedades?orden_por=campo_inexistente")
    assert resp.status_code == 400
    assert "orden_por inválido" in resp.json()["detail"]
