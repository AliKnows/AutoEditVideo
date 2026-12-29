"""Generación del guion a partir del contexto/descripción.

Segmenta el texto libre en frases cortas y legibles para formato vertical 9:16,
añade escenas opcionales de portada y contacto, y soporta conexión opcional a
APIs de IA económicas (ej. Gemini Flash o APIs compatibles con OpenAI) con
respaldo local determinista sin costo.
"""

from __future__ import annotations

import json
import math
import os
import re
import textwrap
from typing import Any

import httpx

MAX_LINE_WIDTH = 22
MAX_SCENE_CHARS = 54
MIN_TOTAL_SECONDS = 30
MAX_TOTAL_SECONDS = 60
TARGET_SCENE_SECONDS = 4.5
MAX_SCENES = 30
DEFAULT_ADVISOR = "Grima Romero Agente"
DEFAULT_PHONE = "978593996"
MARKETING_PHRASES = (
    "Oportunidad única",
    "Invierte con visión",
    "Calidad en cada detalle",
    "Bienestar para tu familia",
    "Un hogar acogedor",
    "Ubicación privilegiada",
    "Listo para construir",
    "Espacios para crecer",
    "Una inversión inteligente",
    "Ubicación estratégica",
    "Cerca de lo que necesitas",
    "Rodeado de oportunidades",
    "Pensado para tu futuro",
    "Invierte en tu futuro",
    "Invierte hoy, construye mañana",
    "Tu próximo hogar",
    "Ideal para una nueva etapa",
)
MAX_MARKETING_PHRASES = 30


def get_ai_status() -> dict[str, Any]:
    """Devuelve información no sensible del proveedor de guion configurado."""
    provider = os.environ.get("AI_PROVIDER", "none").strip().lower()
    if provider == "gemini" and os.environ.get("GEMINI_API_KEY", "").strip():
        return {
            "provider": "gemini",
            "configured": True,
            "model": os.environ.get("GEMINI_MODEL", "gemini-2.5-flash"),
        }
    if provider == "openai_compatible" and os.environ.get("AI_API_KEY", "").strip():
        return {
            "provider": "openai_compatible",
            "configured": True,
            "model": os.environ.get("AI_MODEL", "gpt-4o-mini"),
        }
    return {"provider": "local", "configured": False, "model": "determinista"}


def generate_scenes(
    description: str,
    fields: dict[str, Any] | None = None,
    *,
    num_files: int = 0,
    target_duration: int = MIN_TOTAL_SECONDS,
) -> list[dict[str, Any]]:
    """Genera escenas legibles y ajusta el video a la duración seleccionada.

    Args:
        description: Cadena de texto libre (Contexto / descripción).
        fields: Diccionario opcional con título, precio, ubicación, teléfono.
        num_files: Cantidad de archivos cargados para asegurar cobertura visual.
        target_duration: Duración objetivo del video, entre 30 y 60 segundos.

    Returns:
        Lista de diccionarios con 'text' y 'duration'.
    """
    if not MIN_TOTAL_SECONDS <= target_duration <= MAX_TOTAL_SECONDS:
        raise ValueError("La duración debe estar entre 30 y 60 segundos.")

    fields = fields or {}
    scenes: list[dict[str, Any]] = []

    titulo = " ".join(
        str(fields.get("titulo") or "Venta de inmueble").split()
    )
    precio = str(fields.get("precio") or "").strip()
    ubicacion = str(fields.get("ubicacion") or "").strip()
    detalles = str(fields.get("detalles") or "").strip()
    telefono = " ".join(str(fields.get("telefono") or DEFAULT_PHONE).split())
    asesor = (
        " ".join(str(fields.get("asesor") or DEFAULT_ADVISOR).split())
        or DEFAULT_ADVISOR
    )
    raw_phrases = fields.get("frases") or []
    if isinstance(raw_phrases, str):
        raw_phrases = [raw_phrases]
    selected_phrases = list(
        dict.fromkeys(
            str(phrase).strip()
            for phrase in raw_phrases
            if str(phrase).strip() and len(str(phrase).strip()) <= MAX_SCENE_CHARS
        )
    )[:MAX_MARKETING_PHRASES]

    # 1. Gancho inicial: tipo de propiedad y frase de impacto.
    hook_phrase = selected_phrases[0] if selected_phrases else ""
    title_text = _wrap_text(titulo.upper(), width=14)
    location_text = _wrap_text(f"EN {ubicacion.upper()}", width=22) if ubicacion else ""
    hook_text = _wrap_text(hook_phrase.upper(), width=14)
    intro_lines = [title_text, location_text, hook_text]
    scenes.append(
        {
            "text": "\n".join(line for line in intro_lines if line),
            "title_text": title_text,
            "location_text": location_text,
            "hook_text": hook_text,
            "duration": 4.2,
            "style": "hook",
        }
    )

    # 2. Frases del inmueble (IA opcional o segmentación determinista).
    clean_desc = (description or "").strip()
    detail_fragments = _split_local(detalles)[:3]
    reserved_scenes = (
        2
        + len(selected_phrases[1:])
        + bool(precio)
        + bool(ubicacion)
        + len(detail_fragments)
        + bool(telefono)
    )
    target_scenes = min(
        MAX_SCENES,
        max(
            math.ceil(target_duration / TARGET_SCENE_SECONDS),
            reserved_scenes,
            min(num_files, MAX_SCENES),
        ),
    )
    max_description_scenes = max(0, target_scenes - reserved_scenes)
    fragments = _extract_fragments(clean_desc, fields)[:max_description_scenes]

    for frag in fragments:
        wrapped = _wrap_text(frag, width=MAX_LINE_WIDTH)
        if wrapped:
            scenes.append(
                {
                    "text": wrapped,
                    "duration": _estimate_duration(frag),
                    "style": "caption",
                }
            )

    for detail in detail_fragments:
        scenes.append(
            {
                "text": _wrap_text(detail, width=MAX_LINE_WIDTH),
                "duration": _estimate_duration(detail),
                "style": "caption",
            }
        )

    # 3. Beneficios elegidos por el usuario como acentos del anuncio.
    for phrase in selected_phrases[1:]:
        scenes.append(
            {
                "text": _wrap_text(phrase, width=MAX_LINE_WIDTH),
                "duration": 3.0,
                "style": "highlight",
            }
        )

    # 4. Datos concretos y llamada a la acción.
    if precio:
        scenes.append(
            {
                "text": _wrap_text(f"Precio\n{precio}", width=MAX_LINE_WIDTH),
                "duration": 3.0,
                "style": "caption",
            }
        )
    if ubicacion:
        scenes.append(
            {
                "text": _wrap_text(
                    f"Ubicación\n{ubicacion}", width=MAX_LINE_WIDTH
                ),
                "duration": 3.0,
                "style": "caption",
            }
        )
    scenes.append(
        {
            "text": _wrap_text(
                "Agenda tu visita\nHoy mismo"
                if telefono
                else "Descubre tu próximo hogar",
                width=MAX_LINE_WIDTH,
            ),
            "duration": 3.2,
            "style": "highlight",
        }
    )
    if telefono:
        scenes.append(
            {
                "text": _wrap_text(telefono, width=16),
                "duration": 3.5,
                "style": "closing",
            }
        )

    # 5. Si hay más archivos que escenas, repetir frases clave para mostrarlos.
    if target_scenes > len(scenes) and scenes:
        ending_scene_count = 2 if telefono else 1
        body_scenes = scenes[1:-ending_scene_count]
        source_pool = body_scenes or [
            scene for scene in scenes if scene["style"] not in {"hook", "closing"}
        ] or scenes
        idx = 0
        while len(scenes) < target_scenes:
            sample = source_pool[idx % len(source_pool)]
            scenes.insert(
                len(scenes) - 1,
                {
                    "text": sample["text"],
                    "duration": 3.0,
                    "style": sample.get("style", "caption"),
                },
            )
            idx += 1

    for scene in scenes:
        scene["telefono"] = telefono
        scene["asesor"] = asesor

    # 6. Ajustar la duración al objetivo elegido por el usuario.
    total_duration = sum(s["duration"] for s in scenes)
    factor = target_duration / total_duration
    for scene in scenes[:-1]:
        scene["duration"] = round(scene["duration"] * factor, 2)
    scenes[-1]["duration"] = round(
        target_duration - sum(scene["duration"] for scene in scenes[:-1]), 2
    )

    return scenes


def _extract_fragments(description: str, fields: dict[str, Any]) -> list[str]:
    """Obtiene fragmentos cortos vía IA si está configurada, o localmente."""
    if not description:
        return []

    ai_status = get_ai_status()
    if ai_status["configured"]:
        ai_frags = _try_ai_fragments(description, fields, ai_status)
        if ai_frags:
            return ai_frags

    return _split_local(description)


def _split_local(description: str) -> list[str]:
    """Segmenta el texto de contexto en frases cortas <= MAX_SCENE_CHARS."""
    result: list[str] = []
    raw_fragments = re.split(r"[.\n!?;]+", description)
    for raw in raw_fragments:
        clean = re.sub(r"\s+", " ", raw).strip()
        if not clean:
            continue

        if len(clean) <= MAX_SCENE_CHARS:
            result.append(clean)
            continue

        # Dividir primero por comas; si aún es largo, cortar por palabras
        for sub in re.split(r"[,]+", clean):
            sub_clean = sub.strip()
            if not sub_clean:
                continue
            if len(sub_clean) <= MAX_SCENE_CHARS:
                result.append(sub_clean)
            else:
                result.extend(_chunk_words(sub_clean, MAX_SCENE_CHARS))

    return result


def _chunk_words(text: str, max_chars: int) -> list[str]:
    """Divide una oración larga en bloques de hasta max_chars sin cortar palabras."""
    chunks: list[str] = []
    current: list[str] = []
    current_len = 0
    for word in text.split():
        added = len(word) + (1 if current else 0)
        if current and current_len + added > max_chars:
            chunks.append(" ".join(current))
            current = [word]
            current_len = len(word)
        else:
            current.append(word)
            current_len += added
    if current:
        chunks.append(" ".join(current))
    return chunks


def _wrap_text(text: str, width: int = MAX_LINE_WIDTH) -> str:
    """Ajusta saltos de línea para que el texto sea legible en 1080x1920."""
    lines: list[str] = []
    for paragraph in text.splitlines():
        p = paragraph.strip()
        if not p:
            continue
        lines.extend(textwrap.wrap(p, width=width, break_long_words=True))
    return "\n".join(lines)


def _estimate_duration(text: str) -> float:
    """Estima duración en segundos basada en longitud del texto."""
    duration = len(text) / 14.0
    return round(max(2.5, min(duration, 5.5)), 1)


def _try_ai_fragments(
    description: str,
    fields: dict[str, Any],
    ai_status: dict[str, Any],
) -> list[str] | None:
    """Llama a la API de IA configurada para resumir el contexto en frases cortas.

    Devuelve None si falla o si la respuesta no es válida, activando el respaldo local.
    """
    prompt = (
        "Eres un redactor de videos cortos verticales (9:16) en español. "
        "Convierte el siguiente contexto en una lista JSON de entre 3 y 8 frases "
        "cortas, claras y comerciales (máximo 54 caracteres cada una, sin emojis). "
        'Responde únicamente con JSON válido en formato {"frases": ["..."]}.\n\n'
        f"Contexto: {description}"
    )
    extra = {
        key: fields[key]
        for key in ("titulo", "precio", "ubicacion", "frases")
        if fields.get(key)
    }
    if extra:
        prompt += f"\nDatos adicionales: {json.dumps(extra, ensure_ascii=False)}"

    try:
        provider = ai_status["provider"]
        model = ai_status["model"]
        if provider == "gemini":
            api_key = os.environ["GEMINI_API_KEY"].strip()
            url = (
                f"https://generativelanguage.googleapis.com/v1beta/models/"
                f"{model}:generateContent"
            )
            resp = httpx.post(
                url,
                headers={"x-goog-api-key": api_key, "Content-Type": "application/json"},
                json={
                    "contents": [{"parts": [{"text": prompt}]}],
                    "generationConfig": {
                        "responseMimeType": "application/json",
                        "temperature": 0.4,
                    },
                },
                timeout=12.0,
            )
            resp.raise_for_status()
            data = resp.json()
            raw_text = data["candidates"][0]["content"]["parts"][0]["text"]
        elif provider == "openai_compatible":
            api_key = os.environ["AI_API_KEY"].strip()
            base_url = os.environ.get("AI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
            resp = httpx.post(
                f"{base_url}/chat/completions",
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": model,
                    "messages": [{"role": "user", "content": prompt}],
                    "temperature": 0.4,
                },
                timeout=12.0,
            )
            resp.raise_for_status()
            data = resp.json()
            raw_text = data["choices"][0]["message"]["content"]
        else:
            return None

        parsed = _parse_ai_json(raw_text)
        cleaned: list[str] = []
        for item in parsed:
            text = re.sub(r"\s+", " ", str(item)).strip()
            if text:
                cleaned.extend(_chunk_words(text, MAX_SCENE_CHARS))
        return cleaned or None
    except Exception:  # noqa: BLE001 - siempre respaldamos con segmentación local
        return None


def _parse_ai_json(raw_text: str) -> list[str]:
    """Extrae la lista de frases desde una respuesta JSON (con o sin bloque markdown)."""
    cleaned = raw_text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", cleaned, flags=re.DOTALL).strip()
    payload = json.loads(cleaned)
    if isinstance(payload, dict) and isinstance(payload.get("frases"), list):
        return [str(x) for x in payload["frases"]]
    if isinstance(payload, list):
        return [str(x) for x in payload]
    return []
