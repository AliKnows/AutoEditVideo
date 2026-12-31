"""Tests deterministas de rutas FastAPI y validación de subida (T5 / T7)."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import jobs, main, render


JPEG_BYTES = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"
PNG_BYTES = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"
MP4_BYTES = b"\x00\x00\x00\x18ftypisom\x00\x00\x02\x00isomiso2"


@pytest.fixture()
def isolated_app(tmp_path, monkeypatch):
    """Aísla JOBS_DIR y usa un render stub determinista."""
    target = tmp_path / "jobs"
    monkeypatch.setattr(jobs, "JOBS_DIR", target)

    def fake_render(job_id, files, scenes, output_path, debug_dir=None):
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_bytes(MP4_BYTES)
        if debug_dir:
            debug_dir.mkdir(parents=True, exist_ok=True)
            for i in range(len(scenes)):
                (debug_dir / f"scene_{i:02d}.jpg").write_bytes(JPEG_BYTES)

    monkeypatch.setattr(render, "render_video", fake_render)
    with TestClient(main.app) as client:
        yield client, target


def test_health_config_and_index(isolated_app):
    client, _ = isolated_app

    assert client.get("/health").json() == {"status": "ok"}

    cfg = client.get("/api/config")
    assert cfg.status_code == 200
    assert cfg.json()["max_files"] == 20
    assert "ai" in cfg.json()
    assert "Oportunidad única" in cfg.json()["marketing_phrases"]
    assert "Invierte hoy, construye mañana" in cfg.json()["marketing_phrases"]

    html = client.get("/")
    assert html.status_code == 200
    assert "Observa1" in html.text
    assert "Descripción del inmueble" in html.text
    assert "Detalles adicionales (opcional)" in html.text
    assert "Mostrar precio" in html.text
    assert "Duración objetivo del video" in html.text
    assert 'min="30" max="60"' in html.text
    assert 'value="978593996"' in html.text
    assert 'value="Venta de hotel">Venta de hotel</option>' in html.text
    assert "marketingChoices" in html.text
    assert "marketingPhraseInput" in html.text
    assert "marketingPhraseDefaults" in html.text
    assert "Crear mi video viral" in html.text


def test_ui_grima_eliminada(isolated_app):
    """La landing de marketing ajena al flujo de generación ya no se sirve."""
    client, _ = isolated_app
    assert client.get("/grima").status_code == 404


def test_create_job_and_download_video(isolated_app):
    client, jobs_dir = isolated_app

    resp = client.post(
        "/api/jobs",
        data={
            "contexto": "Departamento luminoso con terraza. Excelente ubicación.",
            "titulo": "Depa Centro",
            "precio": "$180,000",
            "asesor": "Grima Romero Agente",
            "detalles": "Terreno plano con servicios a pie de calle.",
            "frases": [
                "Oportunidad única",
                "Cerca de lo que necesitas",
                "Bienestar para tu familia",
            ],
            "duracion_segundos": "45",
        },
        files=[
            ("files", ("../../hacked.jpg", JPEG_BYTES, "image/jpeg")),
            ("files", ("sala.png", PNG_BYTES, "image/png")),
        ],
    )
    assert resp.status_code == 202
    body = resp.json()
    job_id = body["job_id"]
    assert body["status"] == "queued"

    saved_fields = jobs.read_status(job_id)["fields"]
    assert saved_fields["asesor"] == "Grima Romero Agente"
    assert saved_fields["detalles"] == "Terreno plano con servicios a pie de calle."
    assert saved_fields["frases"] == [
        "Oportunidad única",
        "Cerca de lo que necesitas",
        "Bienestar para tu familia",
    ]
    assert saved_fields["duracion_segundos"] == 45
    assert saved_fields["telefono"] == "978593996"

    main.job_queue.join()

    status_resp = client.get(f"/api/jobs/{job_id}")
    assert status_resp.status_code == 200
    status_data = status_resp.json()
    assert status_data["status"] == "done"
    assert status_data["file_count"] == 2
    assert status_data["video_url"] == f"/api/jobs/{job_id}/video"

    # CA4.5 / CA4.6: nunca usa el nombre original ni permite path traversal
    input_names = sorted(
        p.name for p in (jobs_dir / job_id / "input").iterdir()
    )
    assert len(input_names) == 2
    assert all("hacked" not in name for name in input_names)
    assert input_names[0].startswith("000_")
    assert input_names[1].startswith("001_")

    vid_inline = client.get(f"/api/jobs/{job_id}/video")
    assert vid_inline.status_code == 200
    assert vid_inline.content == MP4_BYTES

    vid_dl = client.get(f"/api/jobs/{job_id}/video?download=1")
    assert vid_dl.status_code == 200
    assert "attachment" in vid_dl.headers.get("content-disposition", "")


def test_rejects_invalid_extension_and_spoofed_magic_bytes(isolated_app):
    client, _ = isolated_app

    bad_ext = client.post(
        "/api/jobs",
        data={"contexto": "Prueba"},
        files=[("files", ("notas.txt", b"hola mundo", "text/plain"))],
    )
    assert bad_ext.status_code == 400
    assert "Formato no permitido" in bad_ext.json()["detail"]

    spoofed = client.post(
        "/api/jobs",
        data={"contexto": "Prueba"},
        files=[("files", ("falsa.jpg", b"esto no es una imagen", "image/jpeg"))],
    )
    assert spoofed.status_code == 400
    assert "contenido real" in spoofed.json()["detail"]

    mismatch = client.post(
        "/api/jobs",
        data={"contexto": "Prueba"},
        files=[("files", ("video_como_foto.jpg", MP4_BYTES, "image/jpeg"))],
    )
    assert mismatch.status_code == 400
    assert "no coincide" in mismatch.json()["detail"]


def test_enforces_max_files_and_max_size(isolated_app, monkeypatch):
    client, _ = isolated_app
    monkeypatch.setenv("MAX_FILES", "1")
    monkeypatch.setenv("MAX_FILE_MB", "1")

    too_many = client.post(
        "/api/jobs",
        data={"contexto": "Prueba"},
        files=[
            ("files", ("a.jpg", JPEG_BYTES, "image/jpeg")),
            ("files", ("b.jpg", JPEG_BYTES, "image/jpeg")),
        ],
    )
    assert too_many.status_code == 400
    assert "máximo permitido es 1" in too_many.json()["detail"]

    oversized = JPEG_BYTES + (b"\x00" * (1024 * 1024 + 10))
    too_big = client.post(
        "/api/jobs",
        data={"contexto": "Prueba"},
        files=[("files", ("grande.jpg", oversized, "image/jpeg"))],
    )
    assert too_big.status_code == 400
    assert "1 MB" in too_big.json()["detail"]


def test_rejects_missing_context_and_invalid_job_id(isolated_app):
    client, _ = isolated_app

    no_context = client.post(
        "/api/jobs",
        data={"contexto": "   "},
        files=[("files", ("a.jpg", JPEG_BYTES, "image/jpeg"))],
    )
    assert no_context.status_code == 400

    assert client.get("/api/jobs/no-es-uuid").status_code == 404
    assert client.get("/api/jobs/00000000-0000-4000-8000-000000000000").status_code == 404


def test_rejects_duration_outside_thirty_to_sixty_seconds(isolated_app):
    client, _ = isolated_app

    resp = client.post(
        "/api/jobs",
        data={"titulo": "Venta de casa", "duracion_segundos": "61"},
        files=[("files", ("a.jpg", JPEG_BYTES, "image/jpeg"))],
    )

    assert resp.status_code == 400
    assert "entre 30 y 60 segundos" in resp.json()["detail"]


def test_versioned_api_health_and_openapi(isolated_app):
    client, _ = isolated_app

    assert client.get("/health/live").status_code == 200
    assert client.get("/health/ready").status_code == 200
    assert client.get("/api/v1/config").status_code == 200

    openapi = client.get("/openapi.json")
    assert openapi.status_code == 200
    paths = openapi.json()["paths"]
    assert "/api/v1/jobs" in paths
    assert "/api/v1/jobs/{job_id}" in paths
    assert "/api/v1/jobs/{job_id}/video" in paths


def test_optional_api_key_and_versioned_video_url(isolated_app, monkeypatch):
    client, _ = isolated_app
    monkeypatch.setenv("OBSERVA1_API_KEY", "test-secret")

    unauthorized = client.post(
        "/api/v1/jobs",
        data={"contexto": "Prueba"},
        files=[("files", ("a.jpg", JPEG_BYTES, "image/jpeg"))],
    )
    assert unauthorized.status_code == 401
    assert "clave API" in unauthorized.json()["detail"]

    authorized = client.post(
        "/api/v1/jobs",
        headers={"X-Observa1-Api-Key": "test-secret"},
        data={"contexto": "Prueba"},
        files=[("files", ("a.jpg", JPEG_BYTES, "image/jpeg"))],
    )
    assert authorized.status_code == 202
    job_id = authorized.json()["job_id"]
    main.job_queue.join()

    status = client.get(
        f"/api/v1/jobs/{job_id}",
        headers={"X-Observa1-Api-Key": "test-secret"},
    )
    assert status.status_code == 200
    assert status.json()["video_url"] == f"/api/v1/jobs/{job_id}/video"


def test_favicon_and_auth_session_authorize_ui(isolated_app, monkeypatch):
    client, _ = isolated_app
    assert client.get("/favicon.ico").status_code == 204
    page = client.get("/").text
    assert 'rel="icon"' in page
    assert 'id="authCard"' in page
    assert 'id="authPassword"' in page

    monkeypatch.delenv("OBSERVA1_API_KEY", raising=False)
    assert client.get("/api/v1/config").json()["auth_required"] is False

    monkeypatch.setenv("OBSERVA1_API_KEY", "test-secret")
    monkeypatch.setenv("PUBLISHER_UI_PASSWORD", "admin-password-1234")
    monkeypatch.setenv("PUBLISHER_UI_SESSION_SECRET", "s" * 40)
    monkeypatch.setenv("ENVIRONMENT", "development")

    assert client.get("/api/v1/config").json()["auth_required"] is True

    login = client.post(
        "/api/tiktok/session",
        json={"password": "admin-password-1234"},
    )
    assert login.status_code == 200
    assert login.json()["authenticated"] is True

    resp = client.post(
        "/api/v1/jobs",
        data={"contexto": "Casa amplia"},
        files=[("files", ("a.jpg", JPEG_BYTES, "image/jpeg"))],
    )
    assert resp.status_code == 202
    main.job_queue.join()


def test_buffer_status_and_videos_do_not_return_503_or_500(isolated_app, monkeypatch):
    from fastapi import HTTPException
    from app import buffer

    client, _ = isolated_app
    monkeypatch.setenv("PUBLISHER_BASE_URL", "")
    monkeypatch.setenv("PUBLISHER_API_KEY", "")

    unconfigured = client.get("/api/buffer/status")
    assert unconfigured.status_code == 200
    assert unconfigured.json()["configured"] is False
    assert unconfigured.json()["connected"] is False

    monkeypatch.setenv("PUBLISHER_BASE_URL", "http://publisher:8100")
    monkeypatch.setenv("PUBLISHER_API_KEY", "p" * 40)

    async def fail_verify(method, path, *, json=None):
        raise HTTPException(status_code=503, detail="No se pudo comunicar con el Publisher.")

    monkeypatch.setattr(buffer, "publisher_json", fail_verify)
    unreachable = client.get("/api/buffer/status")
    assert unreachable.status_code == 200
    assert unreachable.json()["configured"] is True
    assert unreachable.json()["connected"] is False
    assert "Publisher" in (unreachable.json()["error"] or "")

    videos = client.get("/api/buffer/videos")
    assert videos.status_code == 200
    assert "videos" in videos.json()
    assert isinstance(videos.json()["videos"], list)
