"""Generación del guion a partir de la descripción.

Segmenta el texto libre del inmueble en frases cortas y legibles,
y añade escenas de portada y contacto.
"""

import re
from typing import Any


def generate_scenes(description: str, fields: dict[str, Any]) -> list[dict[str, Any]]:
    """Genera una lista de escenas con texto y duración.

    Args:
        description: Texto libre con la descripción del inmueble.
        fields: Diccionario con título, precio, ubicación, teléfono.

    Returns:
        Lista de diccionarios con 'text' y 'duration'.
    """
    scenes = []

    # 1. Portada
    titulo = fields.get("titulo", "Inmueble en Venta")
    precio = fields.get("precio", "")
    ubicacion = fields.get("ubicacion", "")
    
    portada_text = titulo
    if precio:
        portada_text += f"\n{precio}"
    if ubicacion:
        portada_text += f"\n{ubicacion}"
    
    scenes.append({"text": portada_text.strip(), "duration": 4.0})

    # 2. Segmentar descripción
    # Dividir por puntos, comas o saltos de línea
    fragments = re.split(r'[.\n!?;]+', description)
    for frag in fragments:
        clean_frag = frag.strip()
        if not clean_frag:
            continue
        
        # Si el fragmento es muy largo, cortarlo (aproximación simple)
        if len(clean_frag) > 80:
            sub_frags = re.split(r'[,]+', clean_frag)
            for sf in sub_frags:
                csf = sf.strip()
                if csf:
                    scenes.append({"text": csf, "duration": _estimate_duration(csf)})
        else:
            scenes.append({"text": clean_frag, "duration": _estimate_duration(clean_frag)})

    # 3. Cierre / Contacto
    telefono = fields.get("telefono", "")
    if telefono:
        scenes.append({"text": f"Contáctanos al:\n{telefono}", "duration": 4.0})

    # Ajustar duración total para que sea < 60s
    total_duration = sum(s["duration"] for s in scenes)
    if total_duration > 55:
        # Escalar duraciones proporcionalmente
        factor = 55 / total_duration
        for s in scenes:
            s["duration"] = round(s["duration"] * factor, 1)

    return scenes


def _estimate_duration(text: str) -> float:
    """Estima duración en segundos basada en longitud del texto."""
    # Promedio: 15 caracteres por segundo, mínimo 2s, máximo 6s
    duration = len(text) / 15.0
    return max(2.5, min(duration, 6.0))
