# AGENTS.md — Video Inmobiliario (MVP)

Guía breve para agentes/desarrolladores que trabajen en este repositorio.

## Objetivo
Recibir imágenes y/o videos + una descripción de texto y generar automáticamente
un video publicitario vertical **9:16** de **< 60 s** para ventas inmobiliarias,
con efectos de zoom/movimiento y un guion derivado de la descripción quemado en
el video (legible). MVP sin base de datos, sin cuentas y sin publicación en redes.

## Proceso (ODD)
- La especificación viva y el log de requisitos están en
  `odd/tasks/mvp-video-inmobiliario.md` (Specs S1–S8, Tasks T1–T8, Log L1…).
- Antes de tocar código, consulta el documento y cita la Spec/Tarea que aplica.
- Test primero (rojo → verde → refactor) donde exista test determinista.
- Commits de ~400 líneas cambiadas como máximo.

## Estructura
```
app/main.py        Rutas FastAPI
app/jobs.py        Estado de trabajos + cola (un solo worker, sin DB)
app/script.py      Guion a partir de la descripción
app/render.py      FFmpeg (NO importa FastAPI)
app/static/index.html  Única página (CSS/JS vanilla, mobile-first)
tests/             Pruebas deterministas
music/             track.mp3 opcional
data/              Trabajos generados (ignorado por git)
```

## Entorno
- Python 3.12 + FastAPI + uvicorn.
- FFmpeg/ffprobe para todo el procesamiento de video.
- Docker + docker-compose (ffmpeg y DejaVu Sans Bold incluidos en la imagen).

## Ejecutar
```
docker compose up --build      # http://localhost:8000
docker compose run --rm web pytest -q
```
