import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from urllib.parse import parse_qs, urlsplit

from publisher import app as publisher
from publisher import store


def configure(monkeypatch, tmp_path):
    monkeypatch.setenv("ENVIRONMENT", "test")
    monkeypatch.setenv("DEBUG", "false")
    monkeypatch.setenv("TIKTOK_CLIENT_KEY", "test-client-key")
    monkeypatch.setenv("TIKTOK_CLIENT_SECRET", "test-client-secret")
    monkeypatch.setenv("TIKTOK_REDIRECT_URI", "https://publisher.example/tiktok/callback")
    monkeypatch.setenv("PUBLISHER_API_KEY", "a" * 48)
    monkeypatch.setenv("TOKEN_ENCRYPTION_KEY", Fernet.generate_key().decode())
    monkeypatch.setattr(store, "DATABASE_PATH", tmp_path / "publisher.sqlite3")


def test_startup_rejects_missing_required_secrets(monkeypatch):
    for name in (
        "TIKTOK_CLIENT_KEY",
        "TIKTOK_CLIENT_SECRET",
        "TIKTOK_REDIRECT_URI",
        "PUBLISHER_API_KEY",
        "TOKEN_ENCRYPTION_KEY",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("ENVIRONMENT", "production")
    with pytest.raises(RuntimeError, match="Faltan variables obligatorias"):
        publisher.validate_settings()


def test_production_rejects_http_callback_and_debug(monkeypatch, tmp_path):
    configure(monkeypatch, tmp_path)
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv("TIKTOK_REDIRECT_URI", "http://publisher.example/tiktok/callback")
    with pytest.raises(RuntimeError, match="HTTPS"):
        publisher.validate_settings()
    monkeypatch.setenv("TIKTOK_REDIRECT_URI", "https://publisher.example/tiktok/callback")
    monkeypatch.setenv("DEBUG", "true")
    with pytest.raises(RuntimeError, match="DEBUG"):
        publisher.validate_settings()


def test_tokens_are_encrypted_at_rest_and_can_be_decrypted(monkeypatch, tmp_path):
    configure(monkeypatch, tmp_path)
    publisher.initialize_storage()
    token_record = {
        "open_id": "test-open-id",
        "scope": "video.upload",
        "access_token": "access-secret",
        "refresh_token": "refresh-secret",
    }
    publisher.save_tokens(token_record)

    with store._db() as con:
        stored = con.execute("SELECT payload FROM tiktok_accounts").fetchone()["payload"]
    assert "access-secret" not in stored
    assert "refresh-secret" not in stored
    assert publisher._load_tokens() == token_record
    assert (tmp_path / "publisher.sqlite3").stat().st_mode & 0o777 == 0o600


def test_oauth_state_is_single_use(monkeypatch, tmp_path):
    configure(monkeypatch, tmp_path)
    publisher.initialize_storage()
    publisher.save_oauth_state("random-state", 4_000_000_000)
    assert publisher.consume_oauth_state("random-state") is True
    assert publisher.consume_oauth_state("random-state") is False


def test_health_and_callback_are_public_but_connect_and_connection_require_key(
    monkeypatch, tmp_path
):
    configure(monkeypatch, tmp_path)
    with TestClient(publisher.app) as client:
        assert client.get("/health").status_code == 200
        assert client.get("/tiktok/callback").status_code == 400
        assert client.get("/tiktok/connect").status_code == 401
        assert client.get("/tiktok/connection").status_code == 401
        response = client.get(
            "/tiktok/connect",
            headers={"X-Publisher-Api-Key": "a" * 48},
            follow_redirects=False,
        )
        assert response.status_code == 302
        assert "state=" in response.headers["location"]
        parsed = urlsplit(response.headers["location"])
        assert parse_qs(parsed.query)["scope"] == ["video.upload"]


def test_oauth_exchange_saves_open_id_scope_and_real_expiry(monkeypatch, tmp_path):
    configure(monkeypatch, tmp_path)
    real_async_client = publisher.httpx.AsyncClient

    class MockAsyncClient:
        def __init__(self, *args, **kwargs):
            self.client = real_async_client(
                transport=publisher.httpx.MockTransport(
                    lambda request: publisher.httpx.Response(
                        200,
                        json={
                            "access_token": "new-access",
                            "refresh_token": "new-refresh",
                            "open_id": "oauth-user-1",
                            "scope": "video.upload",
                            "expires_in": 4200,
                            "refresh_expires_in": 123456,
                        },
                    )
                )
            )

        async def __aenter__(self):
            return await self.client.__aenter__()

        async def __aexit__(self, *args):
            return await self.client.__aexit__(*args)

    monkeypatch.setattr(publisher.httpx, "AsyncClient", MockAsyncClient)
    store.initialize_storage()
    publisher.save_oauth_state("callback-state", 4_000_000_000)
    with TestClient(publisher.app) as client:
        response = client.get("/tiktok/callback", params={"code": "temporary-code", "state": "callback-state"})
    assert response.status_code == 200
    saved = store.get_account("oauth-user-1")
    assert saved["access_token"] == "new-access"
    assert saved["refresh_token"] == "new-refresh"
    assert saved["scope"] == "video.upload"
    import time
    now = int(time.time())
    assert 0 < saved["access_token_expires_at"] - now <= 4200
    assert 0 < saved["refresh_token_expires_at"] - now <= 123456


def test_callback_rejects_non_object_provider_response(monkeypatch, tmp_path):
    configure(monkeypatch, tmp_path)

    class MockAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def post(self, *args, **kwargs):
            request = publisher.httpx.Request("POST", "https://provider.example/token")
            return publisher.httpx.Response(200, json=["unexpected"], request=request)

    monkeypatch.setattr(publisher.httpx, "AsyncClient", MockAsyncClient)
    store.initialize_storage()
    publisher.save_oauth_state("bad-json-shape", 4_000_000_000)
    with TestClient(publisher.app) as client:
        response = client.get("/tiktok/callback", params={"code": "x", "state": "bad-json-shape"})
    assert response.status_code == 502


def test_upload_endpoint_is_idempotent_and_requires_publisher_key(monkeypatch, tmp_path):
    import asyncio

    configure(monkeypatch, tmp_path)
    store.initialize_storage()
    store.save_account(
        {
            "open_id": "account-1",
            "scope": "video.upload",
            "access_token": "access-token",
            "refresh_token": "refresh-token",
            "access_token_expires_at": 4_000_000_000,
            "refresh_token_expires_at": 4_000_000_000,
        }
    )

    class CapturingQueue:
        def __init__(self):
            self.items = []

        def put_nowait(self, value):
            self.items.append(value)

    queue = CapturingQueue()
    monkeypatch.setattr(publisher, "DRAFT_QUEUE", queue)
    request = publisher.DraftUploadRequest(job_id="12345678-1234-4234-8234-123456789012")
    first = asyncio.run(publisher.upload_draft(request))
    second = asyncio.run(publisher.upload_draft(request))
    assert first["draft_job_id"] == second["draft_job_id"]
    assert first["status"] == "PENDING"
    assert len(queue.items) == 1


def test_refresh_uses_provider_expiry_and_replaces_rotated_refresh_token(monkeypatch, tmp_path):
    import asyncio
    import time

    import httpx

    configure(monkeypatch, tmp_path)
    store.initialize_storage()
    now = int(time.time())
    store.save_account(
        {
            "open_id": "rotate-me",
            "scope": "video.upload",
            "access_token": "expired-access",
            "refresh_token": "old-refresh",
            "access_token_expires_at": now - 1,
            "refresh_token_expires_at": now + 50000,
        }
    )

    def handler(request):
        assert request.url == httpx.URL(publisher.TIKTOK_TOKEN_URL)
        assert request.content and b"old-refresh" in request.content
        return httpx.Response(
            200,
            json={
                "access_token": "rotated-access",
                "refresh_token": "rotated-refresh",
                "open_id": "rotate-me",
                "scope": "video.upload",
                "expires_in": 3210,
                "refresh_expires_in": 654321,
            },
            request=request,
        )

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await publisher.get_valid_access_token("rotate-me", client)

    assert asyncio.run(run()) == "rotated-access"
    stored = store.get_account("rotate-me")
    assert stored["refresh_token"] == "rotated-refresh"
    assert 0 < stored["access_token_expires_at"] - now <= 3210
    assert 0 < stored["refresh_token_expires_at"] - now <= 654321


def test_legacy_single_account_tokens_migrate_without_reencrypting_key(monkeypatch, tmp_path):
    configure(monkeypatch, tmp_path)
    store.initialize_storage()
    payload = {
        "open_id": "legacy-account",
        "scope": "video.upload",
        "access_token": "legacy-access",
        "refresh_token": "legacy-refresh",
        "access_token_expires_at": 4_000_000_000,
        "refresh_token_expires_at": 4_000_000_000,
    }
    encrypted = store._fernet().encrypt(__import__("json").dumps(payload).encode()).decode()
    with store._db() as connection:
        connection.execute(
            "INSERT INTO tiktok_tokens(slot, payload, updated_at) VALUES (1, ?, 123)",
            (encrypted,),
        )

    store.initialize_storage()
    assert store.get_account("legacy-account") == payload
    with store._db() as connection:
        assert connection.execute("SELECT COUNT(*) FROM tiktok_tokens").fetchone()[0] == 0


def test_mocked_draft_worker_reaches_inbox_state_without_real_network(monkeypatch, tmp_path):
    import asyncio

    configure(monkeypatch, tmp_path)
    store.initialize_storage()
    store.save_account(
        {
            "open_id": "draft-account",
            "scope": "video.upload",
            "access_token": "not-returned",
            "refresh_token": "not-returned-either",
            "access_token_expires_at": 4_000_000_000,
            "refresh_token_expires_at": 4_000_000_000,
        }
    )
    job, created = store.create_draft_job(
        "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
        "draft-account",
        "12345678-1234-4234-8234-123456789012",
    )
    assert created

    async def fake_token(open_id):
        assert open_id == "draft-account"
        return "access-secret"

    async def fake_download(_client, _base, _api_key, _job_id, destination):
        destination.write_bytes(b"temporary-mp4")
        return {"status": "done"}

    async def fake_init(_client, token, size):
        assert token == "access-secret"
        assert size == 13
        return "publish-accepted", "https://open-upload.tiktokapis.com/temporary-upload"

    async def fake_transfer(*args):
        return None

    async def fake_status(_client, token, publish_id):
        assert token == "access-secret"
        assert publish_id == "publish-accepted"
        return {"status": "SEND_TO_USER_INBOX"}

    monkeypatch.setattr(publisher, "get_valid_access_token", fake_token)
    monkeypatch.setattr(publisher.content_posting, "download_editor_video", fake_download)
    monkeypatch.setattr(publisher.content_posting, "validate_video", lambda _path: {"size": 13, "mime_type": "video/mp4"})
    monkeypatch.setattr(publisher.content_posting, "initialize_draft", fake_init)
    monkeypatch.setattr(publisher.content_posting, "transfer_file", fake_transfer)
    monkeypatch.setattr(publisher.content_posting, "fetch_status", fake_status)

    async def process_and_poll():
        publisher.STATUS_FETCH_LOCK = asyncio.Lock()
        await publisher._process_draft_upload(job["id"])
        await publisher.POLL_TASKS[job["id"]]

    asyncio.run(process_and_poll())
    completed = store.get_draft_job(job["id"])
    assert completed["status"] == "DRAFT_UPLOADED"
    assert completed["publish_id"] == "publish-accepted"
    assert "upload_url" not in completed
    assert publisher._public_draft_job(completed)["message"].startswith("Tu video se envió a la bandeja")
    assert "access_token" not in publisher._public_draft_job(completed)
    assert "refresh_token" not in publisher._public_draft_job(completed)
    assert [event["status"] for event in store.list_draft_events(job["id"])] == [
        "PENDING",
        "VALIDATING",
        "INITIALIZING",
        "UPLOADING",
        "PROCESSING",
        "DRAFT_UPLOADED",
    ]


def test_storage_enforces_five_pending_drafts_per_open_id(monkeypatch, tmp_path):
    configure(monkeypatch, tmp_path)
    store.initialize_storage()
    for index in range(5):
        store.create_draft_job(
            f"aaaaaaaa-aaaa-4aaa-8aaa-{index:012d}",
            "limit-account",
            f"bbbbbbbb-bbbb-4bbb-8bbb-{index:012d}",
        )
    with pytest.raises(store.DraftLimitReached):
        store.create_draft_job(
            "aaaaaaaa-aaaa-4aaa-8aaa-999999999999",
            "limit-account",
            "bbbbbbbb-bbbb-4bbb-8bbb-999999999999",
        )


def test_public_accounts_endpoint_never_returns_tokens(monkeypatch, tmp_path):
    configure(monkeypatch, tmp_path)
    store.initialize_storage()
    store.save_account(
        {
            "open_id": "safe-account",
            "scope": "video.upload",
            "access_token": "never-return-this",
            "refresh_token": "neither-this",
        }
    )
    with TestClient(publisher.app) as client:
        response = client.get(
            "/tiktok/accounts", headers={"X-Publisher-Api-Key": "a" * 48}
        )
    assert response.status_code == 200
    account = response.json()["accounts"][0]
    assert account["open_id"] == "safe-account"
    assert account["scope"] == "video.upload"
    assert "access_token" not in account
    assert "refresh_token" not in account
    assert "never-return-this" not in response.text
    assert "neither-this" not in response.text


def test_retry_only_requeues_failed_job_proven_safe_to_retry(monkeypatch, tmp_path):
    configure(monkeypatch, tmp_path)

    class CapturingQueue:
        def __init__(self):
            self.items = []

        def put_nowait(self, value):
            self.items.append(value)

    with TestClient(publisher.app) as client:
        queue = CapturingQueue()
        monkeypatch.setattr(publisher, "DRAFT_QUEUE", queue)
        safe_job, _ = store.create_draft_job(
            "11111111-1111-4111-8111-111111111111",
            "open-safe",
            "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
        )
        store.update_draft_job(
            safe_job["id"], status="FAILED", error="VIDEO_MISSING", retry_safe=True
        )
        accepted = client.post(
            f"/tiktok/jobs/{safe_job['id']}/retry",
            headers={"X-Publisher-Api-Key": "a" * 48},
        )
        assert accepted.status_code == 202
        assert accepted.json()["status"] == "PENDING"
        assert accepted.json()["retryable"] is False
        assert queue.items == [safe_job["id"]]

        uncertain_job, _ = store.create_draft_job(
            "22222222-2222-4222-8222-222222222222",
            "open-uncertain",
            "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb",
        )
        store.update_draft_job(
            uncertain_job["id"],
            status="FAILED",
            error="TRANSFER_UNCERTAIN",
            retry_safe=False,
        )
        rejected = client.post(
            f"/tiktok/jobs/{uncertain_job['id']}/retry",
            headers={"X-Publisher-Api-Key": "a" * 48},
        )
        assert rejected.status_code == 409
        assert queue.items == [safe_job["id"]]


def test_existing_upload_database_migrates_retry_safe_column(monkeypatch, tmp_path):
    configure(monkeypatch, tmp_path)
    with store._db() as connection:
        connection.execute(
            "CREATE TABLE draft_uploads ("
            "id TEXT PRIMARY KEY, open_id TEXT NOT NULL, editor_job_id TEXT NOT NULL, "
            "description TEXT, status TEXT NOT NULL, publish_id TEXT, file_size INTEGER, "
            "tiktok_status TEXT, error TEXT, attempts INTEGER NOT NULL DEFAULT 0, "
            "created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL, "
            "UNIQUE(open_id, editor_job_id))"
        )
    store.initialize_storage()
    with store._db() as connection:
        columns = {row["name"]: row for row in connection.execute("PRAGMA table_info(draft_uploads)")}
    assert columns["retry_safe"]["dflt_value"] == "0"

