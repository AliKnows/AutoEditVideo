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
        {"text": "Hermosa casa en la playa", "duration": 3},
        {"text": "Precio increíble: $200,000", "duration": 3},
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
