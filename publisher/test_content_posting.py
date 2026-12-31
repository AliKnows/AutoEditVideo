import asyncio
import json
from types import SimpleNamespace

import httpx
import pytest

from publisher import content_posting as posting


def test_chunk_plan_matches_tiktok_minimum_maximum_and_final_tail():
    assert posting.chunk_plan(4 * 1024 * 1024) == (4 * 1024 * 1024, 1)
    assert posting.chunk_plan(5 * 1024 * 1024) == (5 * 1024 * 1024, 1)
    size = 64 * 1024 * 1024 + 1
    chunk_size, count = posting.chunk_plan(size)
    assert count == 2
    assert 5 * 1024 * 1024 <= chunk_size <= 64 * 1024 * 1024
    assert 5 * 1024 * 1024 <= size - chunk_size <= 128 * 1024 * 1024


def test_chunk_plan_rejects_empty_and_over_four_gibibytes():
    with pytest.raises(posting.ContentPostingError):
        posting.chunk_plan(0)
    with pytest.raises(posting.ContentPostingError):
        posting.chunk_plan(posting.MAX_VIDEO_BYTES + 1)


def test_initialize_uses_inbox_endpoint_and_file_upload(monkeypatch):
    seen = {}

    def handler(request):
        seen["url"] = str(request.url)
        seen["auth"] = request.headers["authorization"]
        seen["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={
                "data": {
                    "publish_id": "draft-1",
                    "upload_url": "https://open-upload.tiktokapis.com/video?upload_token=temporary",
                },
                "error": {"code": "ok", "message": ""},
            },
        )

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await posting.initialize_draft(client, "access-secret", 1024 * 1024)

    assert asyncio.run(run())[0] == "draft-1"
    assert seen["url"] == posting.DRAFT_INIT_URL
    assert seen["auth"] == "Bearer access-secret"
    assert seen["body"]["source_info"]["source"] == "FILE_UPLOAD"
    assert seen["body"]["source_info"]["total_chunk_count"] == 1


def test_query_creator_info_uses_official_endpoint_and_bearer_token():
    seen = {}

    def handler(request):
        seen["url"] = str(request.url)
        seen["method"] = request.method
        seen["auth"] = request.headers["authorization"]
        seen["content_type"] = request.headers["content-type"]
        return httpx.Response(
            200,
            json={
                "data": {
                    "creator_avatar_url": "https://example.test/avatar.jpg",
                    "creator_username": "creator",
                    "creator_nickname": "Creator",
                    "privacy_level_options": ["SELF_ONLY", "PUBLIC_TO_EVERYONE"],
                    "comment_disabled": False,
                    "duet_disabled": True,
                    "stitch_disabled": False,
                    "max_video_post_duration_sec": 300,
                },
                "error": {"code": "ok", "message": ""},
            },
        )

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await posting.query_creator_info(client, "access-secret")

    info = asyncio.run(run())
    assert seen["url"] == posting.CREATOR_INFO_URL
    assert seen["method"] == "POST"
    assert seen["auth"] == "Bearer access-secret"
    assert "application/json" in seen["content_type"]
    assert info["privacy_level_options"] == ["SELF_ONLY", "PUBLIC_TO_EVERYONE"]
    assert info["duet_disabled"] is True
    assert info["max_video_post_duration_sec"] == 300


def test_initialize_direct_sends_post_info_and_file_upload_source():
    seen = {}

    def handler(request):
        seen["url"] = str(request.url)
        seen["auth"] = request.headers["authorization"]
        seen["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={
                "data": {
                    "publish_id": "direct-1",
                    "upload_url": "https://open-upload.tiktokapis.com/video?upload_token=temporary",
                },
                "error": {"code": "ok", "message": ""},
            },
        )

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await posting.initialize_direct(
                client,
                "access-secret",
                1024 * 1024,
                title="Casa en venta",
                privacy_level="SELF_ONLY",
                disable_comment=True,
                disable_duet=False,
                disable_stitch=True,
            )

    assert asyncio.run(run())[0] == "direct-1"
    assert seen["url"] == posting.DIRECT_INIT_URL
    assert seen["auth"] == "Bearer access-secret"
    assert seen["body"]["post_info"] == {
        "title": "Casa en venta",
        "privacy_level": "SELF_ONLY",
        "disable_duet": False,
        "disable_comment": True,
        "disable_stitch": True,
    }
    assert seen["body"]["source_info"]["source"] == "FILE_UPLOAD"
    assert seen["body"]["source_info"]["total_chunk_count"] == 1


def test_transfer_uses_ordered_ranges_and_does_not_send_bearer_token(monkeypatch, tmp_path):
    monkeypatch.setattr(posting, "MIN_CHUNK_BYTES", 5)
    monkeypatch.setattr(posting, "MAX_CHUNK_BYTES", 10)
    seen = []

    def handler(request):
        seen.append((request.headers["content-range"], request.content, "authorization" in request.headers))
        return httpx.Response(201 if len(seen) == 2 else 206)

    file_path = tmp_path / "video.mp4"
    file_path.write_bytes(b"abcdefghijklmno")

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            await posting.transfer_file(client, "https://open-upload.tiktokapis.com/upload", file_path, 15, "video/mp4")

    asyncio.run(run())
    assert seen == [
        ("bytes 0-6/15", b"abcdefg", False),
        ("bytes 7-14/15", b"hijklmno", False),
    ]


def test_transfer_retries_a_tiktok_5xx_chunk_once(monkeypatch, tmp_path):
    monkeypatch.setattr(posting, "MIN_CHUNK_BYTES", 5)
    monkeypatch.setattr(posting, "MAX_CHUNK_BYTES", 10)
    calls = 0

    def handler(request):
        nonlocal calls
        calls += 1
        return httpx.Response(502 if calls == 1 else 201)

    path = tmp_path / "video.mp4"
    path.write_bytes(b"abcdefg")

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            await posting.transfer_file(client, "https://open-upload.tiktokapis.com/upload", path, 7, "video/mp4")

    asyncio.run(run())
    assert calls == 2


def test_validate_video_rejects_bad_magic_bytes(tmp_path):
    path = tmp_path / "video.mp4"
    path.write_bytes(b"not an mp4")
    with pytest.raises(posting.ContentPostingError, match="MP4"):
        posting.validate_video(path)


def test_validate_video_checks_container_codec_dimensions_duration_and_fps(monkeypatch, tmp_path):
    path = tmp_path / "video.mp4"
    path.write_bytes(b"\x00\x00\x00\x18ftypisomdata")
    metadata = {
        "format": {"format_name": "mov,mp4,m4a,3gp,3g2,mj2", "duration": "45.0"},
        "streams": [
            {
                "codec_type": "video",
                "codec_name": "h264",
                "width": 1080,
                "height": 1920,
                "r_frame_rate": "30/1",
            }
        ],
    }
    monkeypatch.setattr(
        posting.subprocess,
        "run",
        lambda *args, **kwargs: SimpleNamespace(stdout=json.dumps(metadata)),
    )
    result = posting.validate_video(path)
    assert result["mime_type"] == "video/mp4"
    assert result["duration"] == 45
    assert result["frame_rate"] == 30


def test_download_editor_video_uses_only_job_routes_and_streams_video(tmp_path):
    job_id = "12345678-1234-4234-8234-123456789012"
    video = b"\x00\x00\x00\x18ftypisomdata"
    requests = []

    def handler(request):
        requests.append((request.url.path, request.headers.get("x-observa1-api-key")))
        if request.url.path == f"/api/jobs/{job_id}":
            return httpx.Response(
                200,
                json={"job_id": job_id, "status": "done", "video_url": f"/api/jobs/{job_id}/video", "video_size_bytes": len(video)},
            )
        return httpx.Response(200, content=video, headers={"Content-Type": "video/mp4"})

    destination = tmp_path / "staged.mp4"

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await posting.download_editor_video(
                client, "http://editor.internal:8000", "editor-key", job_id, destination
            )

    assert asyncio.run(run())["status"] == "done"
    assert destination.read_bytes() == video
    assert requests == [
        (f"/api/jobs/{job_id}", "editor-key"),
        (f"/api/jobs/{job_id}/video", "editor-key"),
    ]


def test_upload_url_rejects_non_tiktok_destination():
    with pytest.raises(posting.ContentPostingError):
        posting._validate_upload_url("https://example.com/upload")


def test_fetch_status_returns_official_inbox_state():
    def handler(request):
        assert request.url == httpx.URL(posting.STATUS_URL)
        assert request.headers["authorization"] == "Bearer access-secret"
        assert json.loads(request.content) == {"publish_id": "publish-1"}
        return httpx.Response(
            200,
            json={"data": {"status": "SEND_TO_USER_INBOX"}, "error": {"code": "ok"}},
        )

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await posting.fetch_status(client, "access-secret", "publish-1")

    assert asyncio.run(run())["status"] == "SEND_TO_USER_INBOX"


def test_draft_init_maps_tiktok_pending_draft_limit():
    def handler(request):
        return httpx.Response(
            403,
            json={"error": {"code": "spam_risk_too_many_pending_share", "message": "limit"}},
            request=request,
        )

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            await posting.initialize_draft(client, "access-secret", 1024 * 1024)

    with pytest.raises(posting.ContentPostingError, match="límite de borradores") as error:
        asyncio.run(run())
    assert error.value.code == "spam_risk_too_many_pending_share"

