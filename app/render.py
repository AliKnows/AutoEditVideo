"""Render de video con FFmpeg.

Genera videos verticales 9:16 (1080x1920) con efectos de zoom (Ken Burns),
superposición de texto y generación de fotogramas de depuración (S9).
No depende de FastAPI.
"""

import os
import subprocess
from pathlib import Path
from typing import Any


def render_video(
    job_id: str,
    files: list[dict[str, Any]],
    scenes: list[dict[str, Any]],
    output_path: Path,
    debug_dir: Path | None = None,
) -> None:
    """Genera el video publicitario a partir de archivos y escenas.

    Args:
        job_id: Identificador del trabajo.
        files: Lista de archivos con 'path' y 'type'.
        scenes: Lista de escenas con 'text' y 'duration'.
        output_path: Ruta donde se guardará el video final.
        debug_dir: Directorio para guardar fotogramas de depuración (opcional).
    """
    if debug_dir:
        debug_dir.mkdir(parents=True, exist_ok=True)

    # Nota: En un MVP simple, asumimos 1 archivo por escena o ciclar archivos.
    # Por ahora, simplificamos: cada escena usa un archivo de la lista.
    
    font_file = os.environ.get("FONT_FILE", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")
    
    filter_complex = ""
    inputs = []
    
    for i, scene in enumerate(scenes):
        file_info = files[i % len(files)]
        fpath = file_info["path"]
        ftype = file_info["type"]
        duration = scene["duration"]
        text = scene["text"]
        
        # Escapar texto para FFmpeg drawtext
        # Reemplazar : por \: y ' por \'
        safe_text = text.replace(":", "\\:").replace("'", "\\'")
        
        input_label = f"v{i}"
        
        if ftype == "image":
            # Para imágenes, no usamos loop en la entrada, dejamos que zoompan genere los frames
            inputs.extend(["-i", fpath])
            total_frames = int(duration * 25)
            # Ken Burns: zoom suave de 1.0 a 1.1
            scene_filter = (
                f"[{i}:v]scale=4320:-1,zoompan=z='zoom+0.001':d={total_frames}:s=1080x1920:fps=25,"
                f"drawtext=fontfile='{font_file}':text='{safe_text}':fontcolor=white:fontsize=60:"
                f"box=1:boxcolor=black@0.5:boxborderw=20:x=(w-text_w)/2:y=h-th-100"
            )
        else:
            # Video: escala y recorta/pad a 1080x1920, luego drawtext
            inputs.extend(["-t", str(duration), "-i", fpath])
            scene_filter = (
                f"[{i}:v]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,"
                f"drawtext=fontfile='{font_file}':text='{safe_text}':fontcolor=white:fontsize=60:"
                f"box=1:boxcolor=black@0.5:boxborderw=20:x=(w-text_w)/2:y=h-th-100"
            )
            
        filter_complex += f"{scene_filter}[s{i}];"
        
        # S9: Generar debug frame para esta escena
        if debug_dir:
            debug_frame_path = debug_dir / f"scene_{i:02d}.jpg"
            _generate_debug_frame(fpath, ftype, safe_text, font_file, debug_frame_path)

    # Concatenar todas las escenas
    concat_inputs = "".join(f"[s{i}]" for i in range(len(scenes)))
    filter_complex += f"{concat_inputs}concat=n={len(scenes)}:v=1:a=0[outv]"
    
    encoder = os.environ.get("VIDEO_ENCODER", "libx264")
    
    cmd = [
        "ffmpeg", "-y",
        *inputs,
        "-filter_complex", filter_complex,
        "-map", "[outv]",
        "-c:v", encoder,
        "-pix_fmt", "yuv420p",
        "-r", "25",
        str(output_path)
    ]
    
    subprocess.run(cmd, capture_output=True, text=True, check=True)


def _generate_debug_frame(
    input_path: str,
    file_type: str,
    text: str,
    font_file: str,
    output_path: Path
) -> None:
    """Genera un único fotograma con el texto aplicado para depuración."""
    if file_type == "image":
        cmd = [
            "ffmpeg", "-y",
            "-i", input_path,
            "-vf", (
                f"scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,"
                f"drawtext=fontfile='{font_file}':text='{text}':fontcolor=white:fontsize=60:"
                f"box=1:boxcolor=black@0.5:boxborderw=20:x=(w-text_w)/2:y=h-th-100"
            ),
            "-vframes", "1",
            str(output_path)
        ]
    else:
        cmd = [
            "ffmpeg", "-y",
            "-ss", "0",
            "-i", input_path,
            "-vf", (
                f"scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,"
                f"drawtext=fontfile='{font_file}':text='{text}':fontcolor=white:fontsize=60:"
                f"box=1:boxcolor=black@0.5:boxborderw=20:x=(w-text_w)/2:y=h-th-100"
            ),
            "-vframes", "1",
            str(output_path)
        ]
    subprocess.run(cmd, capture_output=True, check=True)
