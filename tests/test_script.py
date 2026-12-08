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
        "telefono": "555-0123"
    }
    
    scenes = script.generate_scenes(description, fields)
    
    # Debe haber al menos una escena de portada y una de cierre o contenido
    assert len(scenes) >= 2
    
    # Portada
    portada = scenes[0]
    assert "Casa de Lujo" in portada["text"]
    assert "$250,000" in portada["text"]
    
    # Contenido
    # Las frases largas deben estar segmentadas
    for scene in scenes:
        assert len(scene["text"]) < 100
        assert scene["duration"] > 0
