"""Pruebas de las rutas de Buffer en la UI del generador (/api/buffer/*).

Utiliza mocks para simular respuestas del Publisher sin requerir credenciales reales.
"""

import pytest
from fastapi.testclient import TestClient

from app import jobs, main, buffer


@pytest.fixture()
def buffer_client(tmp_path, monkeypatch):
    monkeypatch.setattr(jobs, "JOBS_DIR", tmp_path / "jobs")
    monkeypatch.setenv("PUBLISHER_BASE_URL", "http://publisher:8100")
    monkeypatch.setenv("PUBLISHER_API_KEY", "publisher-key-for-tests")
    monkeypatch.setenv("BUFFER_API_KEY", "buffer-key-for-tests")
    with TestClient(main.app) as client:
        yield client


async def _fake_publisher_json(method, path, **kwargs):
    """Simula respuestas del Publisher para rutas de Buffer."""
    if path == "/buffer/verify":
        return {"connected": True, "provider": "buffer", "user": {"id": "user-1"}}
    if path == "/buffer/channels":
        return {
            "channels": [
                {
                    "channel_id": "ch-tiktok-1",
                    "platform": "tiktok",
                    "handle": "@usuario",
                    "name": "Mi TikTok",
                    "can_publish": True,
                }
            ]
        }
    if path == "/buffer/videos":
        return {"videos": []}
    if method == "POST" and path == "/buffer/publications":
        return {
            "publication_id": "da2d39ec-3e4e-42b3-ace7-99fed743dd30",
            "channel_id": "ch-tiktok-1",
            "status": "scheduled",
            "message": "Publicación programada en Buffer.",
        }
    if path == "/buffer/publications":
        return {"publications": []}
    if path == "/buffer/publications?limit=50":
        return {"publications": []}
    if path.startswith("/buffer/publications/"):
        return {
            "publication_id": "da2d39ec-3e4e-42b3-ace7-99fed743dd30",
            "channel_id": "ch-tiktok-1",
            "status": "scheduled",
            "message": "Publicación programada en Buffer.",
        }
    raise AssertionError(f"Ruta no esperada: {path}")


def test_buffer_status_connected(buffer_client, monkeypatch):
    monkeypatch.setattr(buffer, "publisher_json", _fake_publisher_json)
    resp = buffer_client.get("/api/buffer/status")
    assert resp.status_code == 200
    data = resp.json()
    assert data["connected"] is True
    assert data["provider"] == "buffer"


def test_buffer_channels_list(buffer_client, monkeypatch):
    monkeypatch.setattr(buffer, "publisher_json", _fake_publisher_json)
    resp = buffer_client.get("/api/buffer/channels")
    assert resp.status_code == 200
    data = resp.json()
    assert len(data) == 1
    assert data[0]["channel_id"] == "ch-tiktok-1"
    assert data[0]["platform"] == "tiktok"
    assert data[0]["can_publish"] is True


def test_buffer_create_publication(buffer_client, monkeypatch, tmp_path):
    monkeypatch.setattr(buffer, "publisher_json", _fake_publisher_json)

    # Crear un job con video done
    job_id = jobs.create_job({"titulo": "Casa en venta", "ubicacion": "Centro"})
    video_path = jobs.job_dir(job_id) / "video.mp4"
    video_path.write_bytes(b"\x00\x00\x00\x18ftypisom")
    jobs.update_status(job_id, status="done", video="video.mp4")

    resp = buffer_client.post(
        "/api/buffer/publications",
        json={
            "job_id": job_id,
            "channel_id": "ch-tiktok-1",
            "text": "Video inmobiliario en venta",
            "method": "automatic",
        },
    )
    assert resp.status_code == 202
    data = resp.json()
    assert data["publication_id"] == "da2d39ec-3e4e-42b3-ace7-99fed743dd30"
    assert data["channel_id"] == "ch-tiktok-1"
    assert data["status"] == "scheduled"


def test_buffer_create_publication_rejects_unfinished_job(buffer_client, monkeypatch):
    monkeypatch.setattr(buffer, "publisher_json", _fake_publisher_json)
    resp = buffer_client.post(
        "/api/buffer/publications",
        json={
            "job_id": "00000000-0000-4000-8000-000000000000",
            "channel_id": "ch-tiktok-1",
            "text": "Prueba",
        },
    )
    assert resp.status_code == 404


def test_buffer_list_publications(buffer_client, monkeypatch):
    monkeypatch.setattr(buffer, "publisher_json", _fake_publisher_json)
    resp = buffer_client.get("/api/buffer/publications")
    assert resp.status_code == 200
    data = resp.json()
    assert isinstance(data, list)


def test_buffer_get_publication(buffer_client, monkeypatch):
    monkeypatch.setattr(buffer, "publisher_json", _fake_publisher_json)
    resp = buffer_client.get(
        "/api/buffer/publications/da2d39ec-3e4e-42b3-ace7-99fed743dd30"
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["publication_id"] == "da2d39ec-3e4e-42b3-ace7-99fed743dd30"


def test_buffer_publisher_not_configured(buffer_client, monkeypatch):
    monkeypatch.setenv("PUBLISHER_BASE_URL", "")
    monkeypatch.setenv("PUBLISHER_API_KEY", "")
    resp = buffer_client.get("/api/buffer/status")
    assert resp.status_code == 200
    data = resp.json()
    assert data["configured"] is False
    assert data["connected"] is False
    assert "Publisher" in data["message"]
