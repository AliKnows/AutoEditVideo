import json
import subprocess
from pathlib import Path

import pytest

from app import render


def get_video_info(path: Path) -> dict:
    cmd = [
        "ffprobe",
        "-v", "error",
        "-select_streams", "v:0",
        "-show_entries", "stream=width,height,duration,r_frame_rate",
        "-of", "json",
        str(path)
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, check=True)
    return json.loads(res.stdout)["streams"][0]


def test_resolve_video_encoder_prefers_libx264(monkeypatch):
    monkeypatch.delenv("VIDEO_ENCODER", raising=False)
    monkeypatch.setattr(
        render.subprocess,
        "run",
        lambda *args, **kwargs: subprocess.CompletedProcess(
            args[0],
            0,
            stdout=" V..... mpeg4 MPEG-4\n V..... libx264 H.264\n",
            stderr="",
        ),
    )

    assert render._resolve_video_encoder() == "libx264"


def test_resolve_video_encoder_falls_back_to_mpeg4(monkeypatch):
    monkeypatch.delenv("VIDEO_ENCODER", raising=False)
    monkeypatch.setattr(
        render.subprocess,
        "run",
        lambda *args, **kwargs: subprocess.CompletedProcess(
            args[0], 0, stdout=" V..... mpeg4 MPEG-4\n", stderr=""
        ),
    )

    assert render._resolve_video_encoder() == "mpeg4"


def test_ffmpeg_failure_includes_stderr(monkeypatch):
    def fail(*args, **kwargs):
        raise subprocess.CalledProcessError(
            8, args[0], stderr="Unknown encoder 'libx264'"
        )

    monkeypatch.setattr(render.subprocess, "run", fail)

    with pytest.raises(RuntimeError, match="Unknown encoder 'libx264'"):
        render._run_ffmpeg(["ffmpeg", "-i", "input.mp4", "output.mp4"])


def test_caption_filter_is_animated_white_text_without_background(tmp_path):
    caption_file = tmp_path / "caption.txt"

    animated = render._build_drawtext_filter(
        "/font.ttf", caption_file, duration=4.0
    )
    static = render._build_drawtext_filter("/font.ttf", caption_file)

    assert "fontcolor=white" in animated
    assert "0.550" in animated
    assert "borderw=" in animated
    assert "alpha=" in animated
    assert "lt(t\\," in animated
    assert "box=" not in animated
    assert "alpha=" not in static
    assert "box=" not in static


def test_hook_zooms_and_highlights_use_safe_margins_and_accent_color(tmp_path):
    caption_file = tmp_path / "caption.txt"

    hook = render._build_drawtext_filter(
        "/font.ttf", caption_file, duration=4.0, style="hook"
    )
    highlight = render._build_drawtext_filter(
        "/font.ttf", caption_file, duration=4.0, style="highlight"
    )
    location = render._build_drawtext_filter(
        "/font.ttf", caption_file, duration=4.0, style="intro_location"
    )
    closing = render._build_drawtext_filter(
        "/font.ttf", caption_file, duration=4.0, style="closing"
    )

    assert "fontsize='68+24*min(t/3\\,1)'" in hook
    assert "fontsize='70+30*min(t/1.5\\,1)'" in closing
    assert "max(108,(w-text_w)/2)" in hook
    assert "fontsize='42'" in location
    assert "fontcolor=white" in hook
    assert "fontcolor=0xF4D277" in highlight
    assert "-56*(1-t/" in highlight


def test_contact_overlay_uses_persistent_phone_and_pulsing_watermark():
    overlay = render._build_contact_overlay_filter(
        "/font.ttf", Path("/tmp/phone.txt"), Path("/tmp/advisor.txt")
    )

    assert "phone.txt" in overlay
    assert "advisor.txt" in overlay
    assert "fontsize='46+6*min(t/0.7\\,1)'" in overlay
    assert "fontsize='52'" not in overlay
    assert "-24*(1-t/0.65)" in overlay
    assert "fontsize=32" in overlay
    assert "alpha='if(lt(t\\," in overlay
    assert "mod(t\\,6)" in overlay
    assert "white@0.55" in overlay
    assert "w-text_w-108" in overlay
    assert "box=" not in overlay


def test_render_writes_phone_number_without_whatsapp_prefix(tmp_path, monkeypatch):
    job_id = "phone-label-check"
    output_path = tmp_path / "video.mp4"
    captured = {}

    monkeypatch.setattr(render, "_resolve_video_encoder", lambda: "libx264")
    monkeypatch.setattr(render, "_resolve_music_path", lambda: None)

    def capture_ffmpeg(cmd):
        phone_path = output_path.parent / f".texts_{job_id}" / "phone.txt"
        captured["phone"] = phone_path.read_text(encoding="utf-8")

    monkeypatch.setattr(render, "_run_ffmpeg", capture_ffmpeg)
    render.render_video(
        job_id=job_id,
        files=[{"path": "tests/assets/test1.jpg", "type": "image"}],
        scenes=[
            {
                "text": "Venta de casa",
                "duration": 3,
                "telefono": "+52 55 1234 5678",
                "asesor": "Grima Romero Agente",
            }
        ],
        output_path=output_path,
    )

    assert captured["phone"] == "+52 55 1234 5678"


def test_render_video_basic(tmp_path):
    # Setup
    job_id = "test-job-render"
    job_dir = tmp_path / job_id
    job_dir.mkdir()
    input_dir = job_dir / "input"
    input_dir.mkdir()
    debug_dir = job_dir / "debug"

    # Assets
    img1 = Path("tests/assets/test1.jpg")
    img2 = Path("tests/assets/test2.jpg")
    
    files = [
        {"path": str(img1), "type": "image"},
        {"path": str(img2), "type": "image"},
    ]

    scenes = [
        {
            "text": "VENTA DE CASA\nOPORTUNIDAD ÚNICA",
            "title_text": "VENTA DE CASA",
            "location_text": "EN COLONIA CENTRO",
            "hook_text": "OPORTUNIDAD ÚNICA",
            "style": "hook",
            "duration": 3,
            "telefono": "+52 55 1234 5678",
            "asesor": "Grima Romero Agente",
        },
        {
            "text": "+52 55 1234 5678",
            "duration": 3,
            "telefono": "+52 55 1234 5678",
            "asesor": "Grima Romero Agente",
            "style": "closing",
        },
    ]
    
    output_path = job_dir / "output.mp4"
    
    # Execute
    render.render_video(
        job_id=job_id,
        files=files,
        scenes=scenes,
        output_path=output_path,
        debug_dir=debug_dir
    )
    
    # Verify Video
    assert output_path.exists()
    info = get_video_info(output_path)
    assert info["width"] == 1080
    assert info["height"] == 1920
    duration = float(info["duration"])
    assert 5.9 < duration < 6.1  # ~6 segundos
    
    # Verify Debug Frames (S9)
    assert debug_dir.exists()
    debug_frames = list(debug_dir.glob("*.jpg"))
    assert len(debug_frames) == 2
