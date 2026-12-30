"""Pruebas para la integración de Buffer (cliente y servicio).

Utiliza mocks para simular respuestas de Buffer API sin requerir credenciales reales.
"""

import asyncio
import json
from datetime import datetime, timezone

import pytest

from publisher.buffer_client import BufferClient, BufferClientError
from publisher.buffer_service import (
    BufferService,
    BufferServiceError,
    MIN_VIDEO_SECONDS,
    MAX_VIDEO_SECONDS,
)
from publisher.buffer_models import BufferPublication, BufferPublishStatus


# ---------------------------------------------------------------------------
# Pruebas de validación de duración
# ---------------------------------------------------------------------------

def test_validate_duration_30_seconds_is_valid():
    BufferService.validate_duration(30)


def test_validate_duration_60_seconds_is_valid():
    BufferService.validate_duration(60)


def test_validate_duration_45_seconds_is_valid():
    BufferService.validate_duration(45)


def test_validate_duration_below_30_rejected():
    with pytest.raises(BufferServiceError) as exc:
        BufferService.validate_duration(29)
    assert exc.value.code == "DURATION_OUT_OF_RANGE"


def test_validate_duration_above_60_rejected():
    with pytest.raises(BufferServiceError) as exc:
        BufferService.validate_duration(61)
    assert exc.value.code == "DURATION_OUT_OF_RANGE"


def test_validate_duration_zero_rejected():
    with pytest.raises(BufferServiceError) as exc:
        BufferService.validate_duration(0)
    assert exc.value.code == "DURATION_OUT_OF_RANGE"


# ---------------------------------------------------------------------------
# Pruebas del cliente de Buffer con mocks
# ---------------------------------------------------------------------------

class FakeResponse:
    def __init__(self, status_code, json_data):
        self.status_code = status_code
        self._json = json_data
        self.text = json.dumps(json_data) if isinstance(json_data, (dict, list)) else str(json_data)

    def json(self):
        return self._json


class FakeClient:
    """Mock de httpx.AsyncClient para pruebas del cliente de Buffer."""

    def __init__(self, responses):
        self.responses = responses  # dict path -> (status, json) or callable
        self.calls = []

    async def request(self, method, url, headers=None, json=None, params=None):
        self.calls.append((method, url, json, params))
        path = url.split("/1")[-1] if "/1" in url else url
        handler = self.responses.get(path)
        if handler is None:
            raise AssertionError(f"Ruta no esperada: {path}")
        if callable(handler):
            return handler(method, json, params)
        status, data = handler
        return FakeResponse(status, data)

    async def aclose(self):
        pass


@pytest.mark.asyncio
async def test_buffer_client_verify_credentials_ok():
    responses = {
        "/user.json": (200, {"id": "user-1", "name": "Usuario Prueba"}),
    }
    fake = FakeClient(responses)
    client = BufferClient(api_key="test-key-123456789012345678901234", client=fake)
    result = await client.verify_credentials()
    assert result["id"] == "user-1"
    assert result["name"] == "Usuario Prueba"
    await client.close()


@pytest.mark.asyncio
async def test_buffer_client_verify_credentials_invalid_key():
    responses = {
        "/user.json": (
            401,
            {"error": {"code": "INVALID_API_KEY", "message": "API key invalida"}},
        ),
    }
    fake = FakeClient(responses)
    client = BufferClient(api_key="bad-key", client=fake)
    with pytest.raises(BufferClientError) as exc:
        await client.verify_credentials()
    assert exc.value.code == "INVALID_API_KEY"
    await client.close()


@pytest.mark.asyncio
async def test_buffer_client_list_profiles():
    responses = {
        "/profiles.json": (
            200,
            [
                {
                    "id": "profile-tiktok-1",
                    "service": "tiktok",
                    "handle": "@usuario",
                    "name": "Mi TikTok",
                    "active": True,
                    "can_publish": True,
                    "capabilities": ["publish", "schedule"],
                },
            ],
        ),
    }
    fake = FakeClient(responses)
    client = BufferClient(api_key="test-key-123456789012345678901234", client=fake)
    result = await client.list_profiles()
    assert len(result) == 1
    assert result[0]["service"] == "tiktok"
    assert result[0]["handle"] == "@usuario"
    await client.close()


# ---------------------------------------------------------------------------
# Pruebas del servicio de Buffer con mocks
# ---------------------------------------------------------------------------

class FakeBufferClient:
    """Mock de BufferClient para pruebas del servicio."""

    def __init__(self, should_fail=False, fail_code="BUFFER_ERROR"):
        self.should_fail = should_fail
        self.fail_code = fail_code
        self.calls = []
        self._update_counter = 0

    async def verify_credentials(self):
        if self.should_fail:
            raise BufferClientError(self.fail_code, "Fallo de prueba")
        return {"connected": True}

    async def list_profiles(self, organization_id=None):
        if self.should_fail:
            raise BufferClientError(self.fail_code, "Fallo de prueba")
        return {
            "channels": [
                {
                    "channel_id": "ch-1",
                    "platform": "tiktok",
                    "handle": "@usuario",
                    "name": "Mi TikTok",
                    "can_publish": True,
                }
            ]
        }

    async def create_media_asset(self, *, file_path, mime_type, size_bytes):
        self.calls.append(("create_media_asset", file_path, mime_type, size_bytes))
        if self.should_fail:
            raise BufferClientError(self.fail_code, "Fallo de subida de medio")
        return {"media_id": "media-abc-123"}

    async def create_update(self, *, profile_ids, text, media_id, scheduled_at, method):
        self._update_counter += 1
        self.calls.append(("create_update", profile_ids, text, media_id, scheduled_at, method))
        if self.should_fail:
            raise BufferClientError(self.fail_code, "Fallo de creacion de publicacion")
        return {"id": f"update-{self._update_counter}"}

    async def get_update_status(self, update_id):
        if self.should_fail:
            raise BufferClientError(self.fail_code, "Fallo de consulta de estado")
        return {"status": "published"}

    async def close(self):
        pass


@pytest.mark.asyncio
async def test_buffer_service_create_publication_success(tmp_path, monkeypatch):
    """Crea una publicación completa con éxito."""
    import publisher.store as store_mod

    # Usar BD temporal
    tmp_db = tmp_path / "buffer_test.sqlite3"
    monkeypatch.setattr(store_mod, "DATABASE_PATH", tmp_db)
    store_mod.initialize_storage()

    fake_client = FakeBufferClient()
    service = BufferService(fake_client)

    # Crear un archivo de video falso
    video_file = tmp_path / "test.mp4"
    video_file.write_bytes(b"\x00\x00\x00\x18ftypisom")

    pub = await service.create_publication(
        channel_id="ch-1",
        local_job_id="job-123",
        local_video_path=str(video_file),
        video_size_bytes=video_file.stat().st_size,
        video_mime_type="video/mp4",
        text="Video inmobiliario en venta",
        method="automatic",
    )

    assert isinstance(pub, BufferPublication)
    assert pub.channel_id == "ch-1"
    assert pub.media_id == "media-abc-123"
    assert pub.status in {"scheduled", "media_uploaded"}
    assert pub.buffer_update_id is not None
    assert pub.buffer_update_id.startswith("update-")
    assert pub.local_job_id == "job-123"
    assert len(fake_client.calls) == 2  # create_media_asset + create_update


@pytest.mark.asyncio
async def test_buffer_service_idempotency(tmp_path, monkeypatch):
    """No duplica publicaciones para el mismo local_job_id."""
    import publisher.store as store_mod

    tmp_db = tmp_path / "buffer_idem.sqlite3"
    monkeypatch.setattr(store_mod, "DATABASE_PATH", tmp_db)
    store_mod.initialize_storage()

    fake_client = FakeBufferClient()
    service = BufferService(fake_client)

    video_file = tmp_path / "test2.mp4"
    video_file.write_bytes(b"\x00\x00\x00\x18ftypisom")

    pub1 = await service.create_publication(
        channel_id="ch-1",
        local_job_id="job-idem",
        local_video_path=str(video_file),
        video_size_bytes=video_file.stat().st_size,
        video_mime_type="video/mp4",
        text="Texto 1",
    )
    pub2 = await service.create_publication(
        channel_id="ch-1",
        local_job_id="job-idem",
        local_video_path=str(video_file),
        video_size_bytes=video_file.stat().st_size,
        video_mime_type="video/mp4",
        text="Texto 2",
    )

    assert pub1.publication_id == pub2.publication_id
    # El segundo llamado no genera llamadas al cliente (idempotencia por local_job_id)
    assert len(fake_client.calls) == 2  # Solo la primera llamada genera llamadas al cliente


@pytest.mark.asyncio
async def test_buffer_service_media_missing_raises():
    """No existe el archivo de video local."""
    fake_client = FakeBufferClient()
    service = BufferService(fake_client)
    with pytest.raises(BufferServiceError) as exc:
        await service.create_publication(
            channel_id="ch-1",
            local_job_id="job-missing",
            local_video_path="/no/existe/video.mp4",
            video_size_bytes=1000,
            video_mime_type="video/mp4",
            text="Texto",
        )
    assert exc.value.code == "VIDEO_MISSING"


@pytest.mark.asyncio
async def test_buffer_service_upload_failure_retryable(tmp_path, monkeypatch):
    """Fallo de Buffer al subir medio es retryable."""
    import publisher.store as store_mod

    tmp_db = tmp_path / "buffer_fail.sqlite3"
    monkeypatch.setattr(store_mod, "DATABASE_PATH", tmp_db)
    store_mod.initialize_storage()

    fake_client = FakeBufferClient(should_fail=True, fail_code="BUFFER_NETWORK_ERROR")
    service = BufferService(fake_client)

    video_file = tmp_path / "test3.mp4"
    video_file.write_bytes(b"\x00\x00\x00\x18ftypisom")

    with pytest.raises(BufferServiceError) as exc:
        await service.create_publication(
            channel_id="ch-1",
            local_job_id="job-fail",
            local_video_path=str(video_file),
            video_size_bytes=video_file.stat().st_size,
            video_mime_type="video/mp4",
            text="Texto",
        )
    assert exc.value.code == "MEDIA_UPLOAD_FAILED"
    assert exc.value.retryable is True


@pytest.mark.asyncio
async def test_buffer_service_get_publication_status(tmp_path, monkeypatch):
    """Consulta y sincroniza el estado de una publicación."""
    import publisher.store as store_mod

    tmp_db = tmp_path / "buffer_status.sqlite3"
    monkeypatch.setattr(store_mod, "DATABASE_PATH", tmp_db)
    store_mod.initialize_storage()

    fake_client = FakeBufferClient()
    service = BufferService(fake_client)

    video_file = tmp_path / "test4.mp4"
    video_file.write_bytes(b"\x00\x00\x00\x18ftypisom")

    pub = await service.create_publication(
        channel_id="ch-1",
        local_job_id="job-status",
        local_video_path=str(video_file),
        video_size_bytes=video_file.stat().st_size,
        video_mime_type="video/mp4",
        text="Texto estado",
    )

    # Consultar estado
    updated = await service.get_publication_status(pub.publication_id)
    assert updated is not None
    assert updated.publication_id == pub.publication_id


def test_min_max_duration_constants():
    assert MIN_VIDEO_SECONDS == 30
    assert MAX_VIDEO_SECONDS == 60
