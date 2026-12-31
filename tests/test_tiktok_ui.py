import pytest
from fastapi.testclient import TestClient

from app import jobs, main, tiktok


@pytest.fixture()
def tiktok_client(tmp_path, monkeypatch):
    monkeypatch.setattr(jobs, "JOBS_DIR", tmp_path / "jobs")
    monkeypatch.setenv("PUBLISHER_BASE_URL", "http://publisher:8100")
    monkeypatch.setenv("PUBLISHER_API_KEY", "publisher-key-for-tests")
    monkeypatch.setenv("PUBLISHER_UI_PASSWORD", "admin-password-for-tests")
    monkeypatch.setenv("PUBLISHER_UI_SESSION_SECRET", "session-secret-for-tests-32-bytes")
    monkeypatch.setenv("ENVIRONMENT", "test")
    with TestClient(main.app) as client:
        yield client


def _login(client: TestClient) -> None:
    response = client.post(
        "/api/tiktok/session",
        json={"password": "admin-password-for-tests"},
    )
    assert response.status_code == 200


def test_ui_has_buffer_connection_and_publish_controls(tiktok_client):
    page = tiktok_client.get("/").text
    assert 'id="bufferVerifyButton"' in page
    assert 'id="bufferPublishButton"' in page
    assert 'id="bufferVideoSelect"' in page
    assert "Enviar a Buffer" in page
    assert "Historial de publicaciones" in page


def test_ui_has_direct_tiktok_draft_controls_and_buffer_on_hold(tiktok_client):
    page = tiktok_client.get("/").text
    assert 'id="tiktokCard"' in page
    assert 'id="tiktokConnectButton"' in page
    assert 'id="tiktokUploadButton"' in page
    assert 'id="tiktokVideoSelect"' in page
    assert 'id="tiktokHistory"' in page
    assert "Enviar a TikTok como borrador" in page
    assert "Content Posting API" in page
    assert "Reintentar carga" in page
    assert 'id="bufferCard"' in page
    assert "En espera" in page
    assert "Buffer en espera" in page
    assert page.index('id="tiktokCard"') < page.index('id="bufferCard"')


def test_ui_has_direct_post_controls_and_creator_options(tiktok_client):
    page = tiktok_client.get("/").text
    assert 'id="tiktokDirectUploadButton"' in page
    assert 'id="tiktokDirectPrivacy"' in page
    assert 'id="tiktokDirectTitle"' in page
    assert 'id="tiktokDirectConsent"' in page
    assert 'id="tiktokDirectComments"' in page
    assert 'id="tiktokDirectDuet"' in page
    assert 'id="tiktokDirectStitch"' in page
    assert "Publicar directamente en TikTok" in page
    assert "video.publish" in page


def test_session_login_is_http_only_and_bad_password_is_rejected(tiktok_client):
    bad = tiktok_client.post("/api/tiktok/session", json={"password": "incorrect"})
    assert bad.status_code == 401
    assert "publisher_ui_session" not in tiktok_client.cookies

    _login(tiktok_client)
    cookie = tiktok_client.cookies.get("publisher_ui_session")
    assert cookie
    assert "HttpOnly" in tiktok_client.cookies.jar._cookies["testserver.local"]["/"]["publisher_ui_session"]._rest


def test_six_character_operator_password_is_accepted(tiktok_client, monkeypatch):
    monkeypatch.setenv("PUBLISHER_UI_PASSWORD", "123456")
    session = tiktok_client.get("/api/tiktok/session")
    assert session.status_code == 200
    assert session.json()["configured"] is True
    response = tiktok_client.post("/api/tiktok/session", json={"password": "123456"})
    assert response.status_code == 200
    assert response.json()["authenticated"] is True


def test_production_session_cookie_is_secure(tiktok_client, monkeypatch):
    monkeypatch.setenv("ENVIRONMENT", "production")
    response = tiktok_client.post(
        "/api/tiktok/session",
        json={"password": "admin-password-for-tests"},
    )
    assert response.status_code == 200
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie
    assert "samesite=strict" in cookie
    assert "secure" in cookie


def test_publisher_routes_require_session_and_status_does_not_expose_tokens(
    tiktok_client, monkeypatch
):
    assert tiktok_client.get("/api/tiktok/status").status_code == 401
    session = tiktok_client.get("/api/tiktok/session").json()
    assert session["publisher_configured"] is True
    assert "publisher-key-for-tests" not in str(session)
    _login(tiktok_client)

    async def fake_request(_method, path, **_kwargs):
        if path == "/tiktok/accounts":
            return {
                "accounts": [
                    {
                        "open_id": "account-1",
                        "scope": "video.upload",
                        "access_token": "do-not-forward-account-token",
                    }
                ]
            }
        if path == "/tiktok/jobs?limit=30":
            return {"jobs": []}
        raise AssertionError(path)

    monkeypatch.setattr(tiktok, "publisher_json", fake_request)
    response = tiktok_client.get("/api/tiktok/status")
    assert response.status_code == 200
    assert response.json()["accounts"][0]["open_id"] == "account-1"
    assert "access_token" not in response.text
    assert "do-not-forward-account-token" not in response.text
    assert "publisher-key-for-tests" not in response.text


def test_completed_video_list_and_draft_request_are_server_side(tiktok_client, monkeypatch):
    _login(tiktok_client)
    job_id = jobs.create_job({"titulo": "Casa", "ubicacion": "Centro"})
    video_path = jobs.job_dir(job_id) / "video.mp4"
    video_path.write_bytes(b"\x00\x00\x00\x18ftypisom")
    jobs.update_status(job_id, status="done", video="video.mp4")

    videos = tiktok_client.get("/api/tiktok/videos")
    assert videos.status_code == 200
    assert videos.json()["videos"][0]["job_id"] == job_id

    calls = []

    async def fake_request(method, path, **kwargs):
        calls.append((method, path, kwargs.get("json")))
        return {
            "draft_job_id": "draft-1",
            "status": "PENDING",
            "message": "Solicitud recibida.",
            "access_token": "do-not-forward-draft-token",
        }

    monkeypatch.setattr(tiktok, "publisher_json", fake_request)
    response = tiktok_client.post(
        "/api/tiktok/drafts",
        json={"job_id": job_id, "open_id": "account-1", "description": "Casa en venta"},
    )
    assert response.status_code == 202
    assert calls == [
        (
            "POST",
            "/tiktok/upload-draft",
            {"job_id": job_id, "open_id": "account-1", "description": "Casa en venta"},
        )
    ]
    assert "publisher-key-for-tests" not in response.text
    assert "do-not-forward-draft-token" not in response.text


def test_creator_info_and_direct_post_are_proxied_server_side(tiktok_client, monkeypatch):
    _login(tiktok_client)
    job_id = jobs.create_job({"titulo": "Casa", "ubicacion": "Centro"})
    video_path = jobs.job_dir(job_id) / "video.mp4"
    video_path.write_bytes(b"\x00\x00\x00\x18ftypisom")
    jobs.update_status(job_id, status="done", video="video.mp4")

    calls = []

    async def fake_request(method, path, **kwargs):
        calls.append((method, path, kwargs.get("json")))
        if path.startswith("/tiktok/creator-info"):
            return {
                "creator_avatar_url": "",
                "creator_username": "creator",
                "creator_nickname": "Creator",
                "privacy_level_options": ["SELF_ONLY"],
                "comment_disabled": False,
                "duet_disabled": True,
                "stitch_disabled": False,
                "max_video_post_duration_sec": 300,
                "access_token": "do-not-forward-creator-token",
            }
        return {
            "draft_job_id": "direct-1",
            "job_id": job_id,
            "mode": "direct",
            "title": "Casa en venta",
            "privacy_level": "SELF_ONLY",
            "status": "PENDING",
            "access_token": "do-not-forward-direct-token",
        }

    monkeypatch.setattr(tiktok, "publisher_json", fake_request)
    info = tiktok_client.get("/api/tiktok/creator-info", params={"open_id": "account-1"})
    assert info.status_code == 200
    assert info.json()["privacy_level_options"] == ["SELF_ONLY"]
    assert "do-not-forward-creator-token" not in info.text

    direct = tiktok_client.post(
        "/api/tiktok/direct",
        json={
            "job_id": job_id,
            "open_id": "account-1",
            "title": "Casa en venta",
            "privacy_level": "SELF_ONLY",
            "disable_comment": False,
            "disable_duet": True,
            "disable_stitch": False,
        },
    )
    assert direct.status_code == 202
    assert direct.json()["mode"] == "direct"
    assert "do-not-forward-direct-token" not in direct.text
    assert calls == [
        ("GET", "/tiktok/creator-info?open_id=account-1", None),
        (
            "POST",
            "/tiktok/upload-direct",
            {
                "job_id": job_id,
                "open_id": "account-1",
                "title": "Casa en venta",
                "privacy_level": "SELF_ONLY",
                "disable_comment": False,
                "disable_duet": True,
                "disable_stitch": False,
            },
        ),
    ]


def test_draft_request_rejects_unfinished_or_missing_job(tiktok_client):
    _login(tiktok_client)
    response = tiktok_client.post(
        "/api/tiktok/drafts",
        json={"job_id": "00000000-0000-4000-8000-000000000000"},
    )
    assert response.status_code == 404


def test_admin_session_authorizes_editor_api_without_exposing_editor_key(tiktok_client, monkeypatch):
    monkeypatch.setenv("OBSERVA1_API_KEY", "editor-internal-key")
    job_id = jobs.create_job({"titulo": "Casa", "ubicacion": "Centro"})
    assert tiktok_client.get(f"/api/jobs/{job_id}").status_code == 401

    _login(tiktok_client)
    response = tiktok_client.get(f"/api/jobs/{job_id}")
    assert response.status_code == 200
    assert "editor-internal-key" not in response.text


def test_safe_retry_is_proxied_without_forwarding_unexpected_fields(tiktok_client, monkeypatch):
    _login(tiktok_client)
    draft_id = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
    calls = []

    async def fake_request(method, path, **kwargs):
        calls.append((method, path, kwargs))
        return {
            "draft_job_id": draft_id,
            "job_id": "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb",
            "status": "PENDING",
            "retryable": False,
            "access_token": "must-not-reach-browser",
        }

    monkeypatch.setattr(tiktok, "publisher_json", fake_request)
    response = tiktok_client.post(f"/api/tiktok/drafts/{draft_id}/retry")
    assert response.status_code == 202
    assert response.json()["retryable"] is False
    assert "must-not-reach-browser" not in response.text
    assert calls[0][0:2] == ("POST", f"/tiktok/jobs/{draft_id}/retry")


def test_connect_redirect_is_validated_and_session_protected(tiktok_client, monkeypatch):
    assert tiktok_client.get("/api/tiktok/connect").status_code == 401
    _login(tiktok_client)

    async def fake_connect():
        return "https://www.tiktok.com/v2/auth/authorize/?state=private-state"

    monkeypatch.setattr(tiktok, "publisher_authorization_url", fake_connect)
    response = tiktok_client.get("/api/tiktok/connect", follow_redirects=False)
    assert response.status_code == 302
    assert response.headers["location"].startswith("https://www.tiktok.com/v2/auth/authorize/")

    async def unsafe_connect():
        return "https://attacker.example/"

    monkeypatch.setattr(tiktok, "publisher_authorization_url", unsafe_connect)
    rejected = tiktok_client.get("/api/tiktok/connect", follow_redirects=False)
    assert rejected.status_code == 502
