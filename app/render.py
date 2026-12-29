"""Render de video compacto con FFmpeg.

Genera videos verticales 9:16 (1080x1920, 30–60 s) con efectos de zoom/pan
(Ken Burns), texto legible superpuesto y fotogramas de depuración (S9).
No importa ni depende de FastAPI (S6).
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

from app.config import get_settings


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
        files: Lista de archivos con 'path' y 'type' ('image' o 'video').
        scenes: Lista de escenas con 'text' y 'duration'.
        output_path: Ruta donde se guardará el video final (.mp4).
        debug_dir: Directorio para guardar fotogramas de depuración (opcional).
    """
    if not files:
        raise ValueError("Se requiere al menos un archivo para renderizar el video.")
    if not scenes:
        raise ValueError("Se requiere al menos una escena para renderizar el video.")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    if debug_dir:
        debug_dir.mkdir(parents=True, exist_ok=True)

    font_file = get_settings().font_file
    safe_font = _escape_ffmpeg_path(font_file)

    text_dir = output_path.parent / f".texts_{job_id}"
    text_dir.mkdir(parents=True, exist_ok=True)
    phone = " ".join(str(scenes[0].get("telefono") or "").split())
    advisor = " ".join(str(scenes[0].get("asesor") or "").split())
    phone_file = text_dir / "phone.txt" if phone else None
    advisor_file = text_dir / "advisor.txt" if advisor else None
    if phone_file:
        phone_file.write_text(phone, encoding="utf-8")
    if advisor_file:
        advisor_file.write_text(advisor, encoding="utf-8")

    filter_parts: list[str] = []
    inputs: list[str] = []

    try:
        for i, scene in enumerate(scenes):
            file_info = files[i % len(files)]
            fpath = str(file_info["path"])
            ftype = file_info.get("type", "image")
            duration = max(1.0, float(scene["duration"]))
            text = str(scene.get("text", "")).strip() or " "
            style = str(scene.get("style") or "caption")
            title = str(scene.get("title_text") or "").strip()
            location = str(scene.get("location_text") or "").strip()
            hook_text = str(scene.get("hook_text") or "").strip()
            display_text = hook_text if title and hook_text else text

            text_file = text_dir / f"scene_{i:02d}.txt"
            text_file.write_text(display_text, encoding="utf-8")
            title_file = text_dir / f"title_{i:02d}.txt" if title else None
            if title_file:
                title_file.write_text(title, encoding="utf-8")
            location_file = (
                text_dir / f"location_{i:02d}.txt" if location else None
            )
            if location_file:
                location_file.write_text(location, encoding="utf-8")
            title_drawtext = (
                _build_drawtext_filter(
                    safe_font, title_file, duration=duration, style="hook"
                )
                if title_file
                else ""
            )
            location_drawtext = (
                _build_drawtext_filter(
                    safe_font, location_file, duration=duration, style="intro_location"
                )
                if location_file
                else ""
            )
            drawtext = _build_drawtext_filter(
                safe_font,
                text_file,
                duration=duration,
                style="highlight" if title_file else style,
            )
            text_filters = ",".join(
                filter_text
                for filter_text in (title_drawtext, location_drawtext, drawtext)
                if filter_text
            )

            if ftype == "image":
                inputs.extend(["-i", fpath])
                total_frames = max(1, int(round(duration * 25)))
                if i % 2 == 0:
                    motion = (
                        f"zoompan=z='min(zoom+0.001,1.15)':"
                        f"x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
                        f"d={total_frames}:s=1080x1920:fps=25"
                    )
                else:
                    motion = (
                        f"zoompan=z='1.12':"
                        f"x='(iw-iw/zoom)*on/{total_frames}':y='ih/2-(ih/zoom/2)':"
                        f"d={total_frames}:s=1080x1920:fps=25"
                    )
                scene_filter = (
                    f"[{i}:v]scale=2160:3840:force_original_aspect_ratio=increase,"
                    f"crop=2160:3840,setsar=1,{motion},setsar=1,"
                    f"{text_filters}[s{i}]"
                )
            else:
                inputs.extend(["-stream_loop", "-1", "-t", f"{duration:.2f}", "-i", fpath])
                scene_filter = (
                    f"[{i}:v]scale=1080:1920:force_original_aspect_ratio=increase,"
                    f"crop=1080:1920,setsar=1,fps=25,setpts=PTS-STARTPTS,"
                    f"{text_filters}[s{i}]"
                )

            filter_parts.append(scene_filter)

            # S9: Generar debug frame obligatorio para revisión visual del texto
            if debug_dir:
                debug_frame_path = debug_dir / f"scene_{i:02d}.jpg"
                _generate_debug_frame(
                    fpath,
                    ftype,
                    safe_font,
                    text_file,
                    debug_frame_path,
                    style="highlight" if title_file else style,
                    title_file=title_file,
                    location_file=location_file,
                    phone_file=phone_file,
                    advisor_file=advisor_file,
                )

        concat_inputs = "".join(f"[s{i}]" for i in range(len(scenes)))
        filter_parts.append(
            f"{concat_inputs}concat=n={len(scenes)}:v=1:a=0[joined]"
        )
        contact_overlay = _build_contact_overlay_filter(
            safe_font, phone_file, advisor_file
        )
        filter_parts.append(
            f"[joined]{contact_overlay}[outv]"
            if contact_overlay
            else "[joined]null[outv]"
        )
        filter_complex = ";".join(filter_parts)

        encoder = _resolve_video_encoder()
        music_path = _resolve_music_path()

        cmd: list[str] = ["ffmpeg", "-y", *inputs]
        if music_path is not None:
            music_idx = len(scenes)
            cmd.extend(["-stream_loop", "-1", "-i", str(music_path)])

        cmd.extend(["-filter_complex", filter_complex, "-map", "[outv]"])

        if music_path is not None:
            cmd.extend(
                [
                    "-map",
                    f"{music_idx}:a",
                    "-c:a",
                    "aac",
                    "-b:a",
                    "96k",
                    "-af",
                    "volume=0.18",
                    "-shortest",
                ]
            )
        else:
            cmd.append("-an")

        cmd.extend(["-c:v", encoder])
        if encoder == "libx264":
            cmd.extend(
                [
                    "-preset",
                    os.environ.get("VIDEO_PRESET", "veryfast"),
                    "-crf",
                    os.environ.get("VIDEO_CRF", "20"),
                    "-maxrate",
                    "5000k",
                    "-bufsize",
                    "10000k",
                ]
            )
        elif encoder == "mpeg4":
            cmd.extend(["-q:v", "5"])

        cmd.extend(
            [
                "-pix_fmt",
                "yuv420p",
                "-movflags",
                "+faststart",
                "-r",
                "25",
                str(output_path),
            ]
        )

        _run_ffmpeg(cmd)

        if debug_dir:
            expected = len(scenes)
            generated = len(list(debug_dir.glob("scene_*.jpg")))
            if generated < expected:
                raise RuntimeError(
                    f"Solo se generaron {generated}/{expected} fotogramas de depuración."
                )
    finally:
        shutil.rmtree(text_dir, ignore_errors=True)


def _resolve_music_path() -> Path | None:
    """Devuelve la ruta de música de fondo opcional si existe y no está vacía."""
    candidate = Path(os.environ.get("MUSIC_FILE", "music/track.mp3"))
    if candidate.is_file() and candidate.stat().st_size > 0:
        return candidate
    return None


def _resolve_video_encoder() -> str:
    """Prefiere H.264 y usa MPEG-4 Part 2 si FFmpeg no incluye libx264."""
    configured = os.environ.get("VIDEO_ENCODER")
    if configured:
        return configured

    result = subprocess.run(
        ["ffmpeg", "-hide_banner", "-encoders"],
        capture_output=True,
        text=True,
        check=True,
    )
    available: set[str] = set()
    for line in result.stdout.splitlines():
        fields = line.split(maxsplit=2)
        if len(fields) >= 2 and fields[0].startswith("V"):
            available.add(fields[1])

    for encoder in ("libx264", "mpeg4"):
        if encoder in available:
            return encoder
    raise RuntimeError(
        "FFmpeg no tiene un codificador de video compatible; "
        "se requiere libx264 o mpeg4."
    )


def _run_ffmpeg(cmd: list[str]) -> None:
    """Ejecuta FFmpeg y conserva su diagnóstico útil en el error del trabajo."""
    try:
        subprocess.run(cmd, capture_output=True, text=True, check=True)
    except subprocess.CalledProcessError as exc:
        details = (exc.stderr or exc.stdout or "").strip()
        if len(details) > 4000:
            details = details[-4000:]
        message = f"FFmpeg terminó con código {exc.returncode}."
        if details:
            message = f"{message} {details}"
        raise RuntimeError(message) from exc


def _escape_ffmpeg_path(raw_path: str | Path) -> str:
    """Escapa rutas para usarlas dentro de comillas simples en filtros FFmpeg."""
    return (
        str(raw_path)
        .replace("\\", "\\\\")
        .replace(":", "\\:")
        .replace("'", "\\'")
    )


def _build_drawtext_filter(
    safe_font: str,
    text_file: Path,
    duration: float | None = None,
    *,
    style: str = "caption",
) -> str:
    """Construye texto animado con margen seguro, contorno y sin caja."""
    safe_txt = _escape_ffmpeg_path(text_file)
    if style == "hook":
        fontsize, line_spacing, y = "68+24*min(t/3\\,1)", 20, "h*0.31-th/2"
    elif style == "closing":
        fontsize, line_spacing, y = "70+30*min(t/1.5\\,1)", 12, "h*0.48-th/2"
    elif style == "intro_location":
        fontsize, line_spacing, y = 42, 8, "h*0.49-th/2"
    elif style == "highlight":
        fontsize, line_spacing, y = 62, 14, "h*0.63-th/2"
    else:
        fontsize, line_spacing, y = 68, 16, "h*0.70-th/2"

    x = "max(108,(w-text_w)/2)"
    font_color = "0xF4D277" if style == "highlight" else "white"
    border_width = 5 if style == "closing" else 4
    animation = ""
    if duration is not None:
        fade = min(0.55, duration / 4)
        fade_out_start = duration - fade
        alpha = (
            f"if(lt(t\\,{fade:.3f})\\,t/{fade:.3f}\\,"
            f"if(gt(t\\,{fade_out_start:.3f})\\,"
            f"({duration:.3f}-t)/{fade:.3f}\\,1))"
        )
        if style == "highlight":
            x += f"+if(lt(t\\,{fade:.3f})\\,-56*(1-t/{fade:.3f})\\,0)"
        elif style not in {"hook", "closing"}:
            y += (
                f"+if(lt(t\\,{fade:.3f})\\,40*(1-t/{fade:.3f})\\,"
                f"if(gt(t\\,{fade_out_start:.3f})\\,"
                f"-24*(t-{fade_out_start:.3f})/{fade:.3f}\\,0))"
            )
        animation = f":alpha='{alpha}'"

    return (
        f"drawtext=fontfile='{safe_font}':textfile='{safe_txt}':expansion=none:"
        f"fontcolor={font_color}:fontsize='{fontsize}':line_spacing={line_spacing}:"
        f"borderw={border_width}:bordercolor=black@0.78:"
        f"shadowcolor=black@0.82:shadowx=0:shadowy=5:"
        f"x='{x}':y='{y}'{animation}"
    )


def _build_contact_overlay_filter(
    safe_font: str,
    phone_file: Path | None,
    advisor_file: Path | None,
    *,
    animated: bool = True,
) -> str:
    """Mantiene el teléfono visible y hace pulsar la marca de agua del asesor."""
    overlays: list[str] = []
    if phone_file is not None:
        y = "h*0.055"
        phone_fontsize = "52"
        alpha = ""
        if animated:
            phone_fontsize = "46+6*min(t/0.7\\,1)"
            y += "+if(lt(t\\,0.65)\\,-24*(1-t/0.65)\\,0)"
            alpha = ":alpha='if(lt(t\\,0.65)\\,t/0.65\\,1)'"
        overlays.append(
            f"drawtext=fontfile='{safe_font}':"
            f"textfile='{_escape_ffmpeg_path(phone_file)}':expansion=none:"
            f"fontcolor=white:fontsize='{phone_fontsize}':line_spacing=4:"
            f"borderw=4:bordercolor=black@0.82:"
            f"shadowcolor=black@0.82:shadowx=0:shadowy=4:"
            f"x='max(108,(w-text_w)/2)':y='{y}'{alpha}"
        )

    if advisor_file is not None:
        if animated:
            pulse = "mod(t\\,6)"
            alpha = (
                f"if(lt({pulse}\\,0.4)\\,{pulse}/0.4\\,"
                f"if(lt({pulse}\\,1.8)\\,1\\,"
                f"if(lt({pulse}\\,2.2)\\,(2.2-{pulse})/0.4\\,0)))"
            )
            position_cycle = "mod(t\\,10)"
            x = (
                f"if(lt({position_cycle}\\,5)\\,108\\,"
                f"w-text_w-108)"
            )
            y = (
                f"if(lt({position_cycle}\\,5)\\,h*0.14\\,"
                f"h*0.86-th)"
            )
            alpha_filter = f":alpha='{alpha}'"
        else:
            x, y, alpha_filter = "w-text_w-108", "h*0.14", ""
        overlays.append(
            f"drawtext=fontfile='{safe_font}':"
            f"textfile='{_escape_ffmpeg_path(advisor_file)}':expansion=none:"
            f"fontcolor=white@0.55:fontsize=32:line_spacing=4:"
            f"borderw=2:bordercolor=black@0.72:"
            f"shadowcolor=black@0.65:shadowx=0:shadowy=3:"
            f"x='{x}':y='{y}'{alpha_filter}"
        )
    return ",".join(overlays)


def _generate_debug_frame(
    input_path: str,
    file_type: str,
    safe_font: str,
    text_file: Path,
    output_path: Path,
    *,
    style: str = "caption",
    title_file: Path | None = None,
    location_file: Path | None = None,
    phone_file: Path | None = None,
    advisor_file: Path | None = None,
) -> None:
    """Genera un único fotograma con el texto aplicado para depuración (S9)."""
    drawtext = _build_drawtext_filter(safe_font, text_file, style=style)
    title_drawtext = (
        _build_drawtext_filter(safe_font, title_file, style="hook")
        if title_file is not None
        else ""
    )
    location_drawtext = (
        _build_drawtext_filter(safe_font, location_file, style="intro_location")
        if location_file is not None
        else ""
    )
    text_filters = ",".join(
        filter_text
        for filter_text in (title_drawtext, location_drawtext, drawtext)
        if filter_text
    )
    contact_overlay = _build_contact_overlay_filter(
        safe_font, phone_file, advisor_file, animated=False
    )
    vf = (
        f"scale=1080:1920:force_original_aspect_ratio=increase,"
        f"crop=1080:1920,setsar=1,{text_filters}"
        f"{',' + contact_overlay if contact_overlay else ''}"
    )
    cmd = ["ffmpeg", "-y"]
    if file_type != "image":
        cmd.extend(["-ss", "0"])
    cmd.extend(["-i", input_path, "-vf", vf, "-vframes", "1", str(output_path)])
    _run_ffmpeg(cmd)
