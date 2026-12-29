import pytest

from app import script


def test_generate_scenes_basic():
    description = (
        "Hermosa casa de dos pisos con acabados de lujo. "
        "Cuenta con 3 habitaciones amplias y 2 baños modernos. "
        "Ubicada en zona residencial tranquila, cerca de centros comerciales."
    )
    fields = {
        "titulo": "Casa de Lujo",
        "precio": "$250,000",
        "ubicacion": "San José",
        "telefono": "555-0123",
    }

    scenes = script.generate_scenes(description, fields)

    assert len(scenes) >= 2

    hook = scenes[0]
    assert "CASA DE LUJO" in hook["text"]
    assert hook["style"] == "hook"
    assert any("$250,000" in scene["text"] for scene in scenes)

    for scene in scenes:
        assert len(scene["text"]) < 100
        assert scene["duration"] > 0

    assert sum(s["duration"] for s in scenes) == pytest.approx(60, abs=0.01)


def test_generate_scenes_context_only_and_num_files():
    scenes = script.generate_scenes(
        "Espacio moderno listo para estrenar. Excelente ubicación.",
        {"titulo": "", "precio": "", "ubicacion": "", "telefono": ""},
        num_files=5,
    )
    assert len(scenes) >= 5
    assert all(s["text"].strip() for s in scenes)
    assert sum(s["duration"] for s in scenes) == pytest.approx(60, abs=0.01)


def test_long_description_becomes_short_mobile_captions():
    description = (
        "Una casa luminosa con amplios espacios para compartir en familia "
        "cocina renovada y acabados modernos ubicada cerca de parques "
        "escuelas y todos los servicios que necesitas"
    )

    scenes = script.generate_scenes(description)

    captions = [scene["text"] for scene in scenes]
    assert len(captions) > 1
    assert script.MAX_SCENE_CHARS <= 54
    assert script.MAX_LINE_WIDTH <= 22
    for caption in captions:
        assert len(caption.replace("\n", " ")) <= 54
        assert all(
            len(line) <= 22 for line in caption.splitlines()
        )
    assert all(scene["duration"] >= 2.5 for scene in scenes)


def test_all_scene_lines_fit_mobile_width():
    """CA10.1: cada línea de texto cabe en móvil (≤22 chars) y las frases
    de cuerpo (no el titular de apertura) tienen ≤54 caracteres."""
    scenes = script.generate_scenes(
        "Casa amplia con jardín y excelente ubicación cerca de todos los servicios.",
        {
            "titulo": "Venta de casa de lujo en la ciudad",
            "precio": "$250,000",
            "ubicacion": "Colonia Centro",
            "telefono": "+52 55 1234 5678",
            "asesor": "Grima Romero Agente",
            "frases": list(script.MARKETING_PHRASES),
        },
        target_duration=45,
    )

    assert scenes, "debe generarse al menos una escena"
    for scene in scenes:
        for line in scene["text"].splitlines():
            assert len(line) <= script.MAX_LINE_WIDTH, line
    for scene in scenes:
        if scene["style"] != "hook":
            flat = " ".join(scene["text"].split())
            assert len(flat) <= script.MAX_SCENE_CHARS, flat


def test_viral_scenes_include_hook_selected_phrases_and_contact():
    fields = {
        "titulo": "Venta de casa",
        "precio": "",
        "ubicacion": "Colonia Centro",
        "telefono": "+52 55 1234 5678",
        "asesor": "Grima Romero Agente",
        "frases": ["Oportunidad única", "Bienestar para tu familia"],
    }

    scenes = script.generate_scenes("", fields, num_files=1)

    assert scenes[0]["style"] == "hook"
    assert "VENTA DE CASA" in scenes[0]["text"]
    assert "EN COLONIA CENTRO" in scenes[0]["text"]
    assert "OPORTUNIDAD ÚNICA" in " ".join(scenes[0]["text"].split())
    assert any("Colonia Centro" in scene["text"] for scene in scenes)
    assert any(scene.get("style") == "highlight" for scene in scenes)
    assert any(
        "Bienestar para tu familia" in " ".join(scene["text"].split())
        for scene in scenes
    )
    assert not any("Precio" in scene["text"] for scene in scenes)
    assert all(scene["telefono"] == fields["telefono"] for scene in scenes)
    assert all(scene["asesor"] == fields["asesor"] for scene in scenes)


def test_custom_marketing_phrases_are_kept_in_the_script():
    custom_phrase = "Cerca de lo que necesitas"
    scenes = script.generate_scenes(
        "",
        {
            "titulo": "Venta de casa",
            "telefono": "978593996",
            "frases": [custom_phrase],
        },
    )

    assert custom_phrase.upper() in " ".join(
        " ".join(scene["text"].split()) for scene in scenes
    )

    no_phrases = script.generate_scenes(
        "", {"titulo": "Venta de casa", "telefono": "978593996", "frases": []}
    )
    assert "OPORTUNIDAD ÚNICA" not in " ".join(
        " ".join(scene["text"].split()) for scene in no_phrases
    )


def test_hotel_is_supported_as_a_promotional_title():
    scenes = script.generate_scenes(
        "",
        {"titulo": "Venta de hotel", "ubicacion": "Centro", "telefono": "555-0100"},
    )

    assert "VENTA DE HOTEL" in scenes[0]["text"]


def test_optional_details_are_added_and_phone_closes_the_video():
    scenes = script.generate_scenes(
        "",
        {
            "titulo": "Venta de terreno",
            "ubicacion": "Colonia Centro",
            "telefono": "+52 55 1234 5678",
            "detalles": "Terreno plano de 500 m2 con servicios.",
        },
    )

    assert any(
        "Terreno plano de 500 m2 con servicios"
        in " ".join(scene["text"].split())
        for scene in scenes
    )
    assert scenes[-1]["style"] == "closing"
    assert scenes[-1]["text"] == "+52 55 1234 5678"


@pytest.mark.parametrize("target_duration", [30, 60])
def test_long_promotional_script_matches_selected_duration(target_duration):
    description = " ".join(
        ["Casa amplia con jardín y excelente ubicación."] * 100
    )
    fields = {
        "titulo": "Venta de casa",
        "precio": "$250,000",
        "ubicacion": "Colonia Centro",
        "telefono": "+52 55 1234 5678",
        "frases": list(script.MARKETING_PHRASES),
    }

    scenes = script.generate_scenes(
        description,
        fields,
        num_files=20,
        target_duration=target_duration,
    )
    all_text = " ".join(
        " ".join(scene["text"].split()) for scene in scenes
    ).casefold()

    assert sum(scene["duration"] for scene in scenes) == pytest.approx(
        target_duration, abs=0.01
    )
    assert "venta de casa" in all_text
    assert "$250,000" in all_text
    assert "colonia centro" in all_text
    assert "agenda tu visita" in all_text
    assert all(phrase.casefold() in all_text for phrase in script.MARKETING_PHRASES)


def test_ai_status_defaults_to_local(monkeypatch):
    monkeypatch.delenv("AI_PROVIDER", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("AI_API_KEY", raising=False)
    status = script.get_ai_status()
    assert status["provider"] == "local"
    assert status["configured"] is False
