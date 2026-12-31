"""Pruebas para la integraci\u00f3n de Buffer (cliente y servicio).

Utiliza mocks para simular respuestas de Buffer API sin requerir credenciales reales.
Buffer usa GraphQL (endpoint https://api.buffer.com) y protocolo tus para subida de medios.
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
from publisher.buffer_models import BufferPublication


# ---------------------------------------------------------------------------
# Pruebas de validaci\u00f3n de duraci\u00f3n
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
# Pruebas del cliente de Buffer con mocks (GraphQL)
# ---------------------------------------------------------------------------

class FakeGraphQLResponse:
    """Respuesta simulada de httpx para GraphQL."""

    def __init__(self, status_code, json_data):
        self.status_code = status_code
        self._json = json_data
        self.text = json.dumps(json_data) if isinstance(json_data, (dict, list)) else str(json_data)

    def json(self):
        return self._json


class FakeGraphQLClient:
    """Mock de httpx.AsyncClient para pruebas del cliente de Buffer (GraphQL)."""

    def __init__(self, responses):
        self.responses = responses
        self.calls = []

    async def post(self, url, headers=None, json=None):
        self.calls.append((url, json))
        # Todas las llamadas van al mismo endpoint GraphQL
        query = json.get("query", "") if json else ""
        if "GetAccount" in query or "account" in query.lower():
            status, data = self.responses.get("account", (200, {"data": {"account": {}}}))
        elif "GetChannels" in query or "channels" in query.lower():
            status, data = self.responses.get("channels", (200, {"data": {"channels": []}}))
        elif "CreatePost" in query or "createPost" in query.lower():
            status, data = self.responses.get("create_post", (200, {"data": {"createPost": {}}}))
        elif "GetPost" in query or "get_post" in query.lower():
            status, data = self.responses.get("get_post", (200, {"data": {"post": {}}}))
        elif "GetAssets" in query or "assets" in query.lower():
            status, data = self.responses.get("assets", (200, {"data": {"assets": {"edges": []}}}))
        else:
            raise AssertionError(f"Consulta GraphQL no esperada: {query[:100]}")
        return FakeGraphQLResponse(status, data)

    async def aclose(self):
        pass


@pytest.mark.asyncio
async def test_buffer_client_get_account_ok():
    responses = {
        "account": (
            200,
            {"data": {"account": {"id": "acc-1", "email": "u@test.com", "name": "Usuario Prueba",
                                "organizations": [{"id": "org-1", "name": "Mi Org", "ownerEmail": "u@test.com"}]}}},
        ),
    }
    fake = FakeGraphQLClient(responses)
    client = BufferClient(api_key="test-key-123456789012345678901234", organization_id="org-1", client=fake)
    result = await client.get_account()
    account = result["account"]
    assert account["id"] == "acc-1"
    assert account["name"] == "Usuario Prueba"
    assert len(account["organizations"]) == 1
    assert account["organizations"][0]["id"] == "org-1"
    await client.close()


@pytest.mark.asyncio
async def test_buffer_client_get_account_invalid_key():
    responses = {
        "account": (
            200,
            {"errors": [{"message": "Not authorized", "extensions": {"code": "UNAUTHORIZED"}}]},
        ),
    }
    fake = FakeGraphQLClient(responses)
    client = BufferClient(api_key="bad-key", organization_id="org-1", client=fake)
    with pytest.raises(BufferClientError) as exc:
        await client.get_account()
    assert exc.value.code == "UNAUTHORIZED"
    await client.close()


@pytest.mark.asyncio
async def test_buffer_client_get_channels():
    responses = {
        "channels": (
            200,
            {"data": {"channels": [
                {
                    "id": "ch-tiktok-1",
                    "name": "Mi TikTok",
                    "displayName": "@usuario",
                    "service": "tiktok",
                    "avatar": "",
                    "isQueuePaused": False,
                }
            ]}},
        ),
    }
    fake = FakeGraphQLClient(responses)
    client = BufferClient(api_key="test-key-123456789012345678901234", organization_id="org-1", client=fake)
    result = await client.get_channels()
    channels = result["channels"]
    assert len(channels) == 1
    assert channels[0]["service"] == "tiktok"
    assert channels[0]["name"] == "Mi TikTok"
    assert channels[0]["isQueuePaused"] is False
    await client.close()


@pytest.mark.asyncio
async def test_buffer_client_get_channels_missing_org_id():
    client = BufferClient(api_key="test-key", organization_id=None)
    with pytest.raises(BufferClientError) as exc:
        await client.get_channels()
    assert exc.value.code == "BUFFER_ORG_ID_MISSING"
    await client.close()


# ---------------------------------------------------------------------------
# Pruebas del servicio de Buffer con mocks
# ---------------------------------------------------------------------------

class FakeBufferClient:
    """Mock de BufferClient para pruebas del servicio (GraphQL)."""

    def __init__(self, should_fail=False, fail_code="BUFFER_ERROR"):
        self.should_fail = should_fail
        self.fail_code = fail_code
        self.calls = []
        self._post_counter = 0

    async def get_account(self):
        if self.should_fail:
            raise BufferClientError(self.fail_code, "Fallo de prueba")
        return {
            "id": "acc-1",
            "name": "Usuario Prueba",
            "email": "u@test.com",
            "organizations": [{"id": "org-1", "name": "Mi Org"}],
        }

    async def get_channels(self, organization_id=None):
        if self.should_fail:
            raise BufferClientError(self.fail_code, "Fallo de prueba")
        return {
            "channels": [
                {
                    "id": "ch-1",
                    "platform": "tiktok",
                    "handle": "@usuario",
                    "name": "Mi TikTok",
                    "can_publish": True,
                }
            ]
        }

    async def upload_file(self, *, file_path, mime_type):
        self.calls.append(("upload_file", file_path, mime_type))
        if self.should_fail:
            raise BufferClientError(self.fail_code, "Fallo de subida de medio")
        return {
            "id": "media-abc-123",
            "type": "video",
            "mime_type": mime_type,
            "size": 12345,
            "status": "ready",
            "source": "https://buffer-media.example.com/media-abc-123",
        }

    async def create_post(self, *, channel_id, text, asset_id, scheduling_type, mode, due_at=None):
        self._post_counter += 1
        self.calls.append(("create_post", channel_id, text, asset_id, scheduling_type, mode, due_at))
        if self.should_fail:
            raise BufferClientError(self.fail_code, "Fallo de creaci\u00f3n de publicaci\u00f3n")
        return {
            "publication_id": f"post-{self._post_counter}",
            "text": text,
            "scheduling_type": scheduling_type,
            "due_at": due_at,
            "status": "scheduled" if due_at else "queued",
            "channel_id": channel_id,
        }

    async def get_post_status(self, post_id):
        if self.should_fail:
            raise BufferClientError(self.fail_code, "Fallo de consulta de estado")
        return {
            "publication_id": post_id,
            "text": "Texto de prueba",
            "status": "published",
            "due_at": None,
            "sent_at": None,
            "channel_id": "ch-1",
        }

    async def close(self):
        pass


@pytest.mark.asyncio
async def test_buffer_service_create_publication_success(tmp_path, monkeypatch):
    """Crea una publicaci\u00f3n completa con \u00e9xito."""
    import publisher.store as store_mod

    tmp_db = tmp_path / "buffer_test.sqlite3"
    monkeypatch.setattr(store_mod, "DATABASE_PATH", tmp_db)
    store_mod.initialize_storage()

    fake_client = FakeBufferClient()
    service = BufferService(fake_client)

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
    assert pub.status in {"scheduled", "media_uploaded", "queued"}
    assert pub.buffer_update_id is not None
    assert pub.buffer_update_id.startswith("post-")
    assert pub.local_job_id == "job-123"
    assert len(fake_client.calls) == 2  # upload_file + create_post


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

    fake_client = FakeBufferClient(should_fail=True, fail_code="BUFFER_UPLOAD_NETWORK_ERROR")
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
    """Consulta y sincroniza el estado de una publicaci\u00f3n."""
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


@pytest.mark.asyncio
async def test_buffer_service_unwraps_graphql_account_and_maps_channels():
    """El servicio consume las respuestas GraphQL reales del cliente."""

    class GraphQLShapedClient:
        async def get_account(self):
            return {
                "account": {
                    "id": "acc-1",
                    "name": "Usuario",
                    "email": "u@test.com",
                    "organizations": [{"id": "org-1", "name": "Mi Org"}],
                }
            }

        async def get_channels(self):
            return {
                "channels": [
                    {
                        "id": "ch-1",
                        "service": "tiktok",
                        "displayName": "@usuario",
                        "name": "Mi TikTok",
                        "isQueuePaused": False,
                    }
                ]
            }

    service = BufferService(GraphQLShapedClient())

    connection = await service.verify_connection()
    assert connection["connected"] is True
    assert connection["account"]["id"] == "acc-1"
    assert connection["organizations"] == [{"id": "org-1", "name": "Mi Org"}]

    channels = await service.list_channels()
    assert channels["error"] is None
    assert channels["channels"][0]["channel_id"] == "ch-1"
    assert channels["channels"][0]["platform"] == "tiktok"
    assert channels["channels"][0]["handle"] == "@usuario"
    assert channels["channels"][0]["can_publish"] is True
