# Video Inmobiliario — MVP

Genera, de forma automática, un video publicitario vertical **9:16** (< 60 s)
para ventas inmobiliarias a partir de imágenes y/o videos + una descripción de
texto. Pensado para usarse cómodamente desde el celular.

- Backend: Python 3.12 + FastAPI + uvicorn.
- Procesamiento de video: FFmpeg / ffprobe.
- Frontend: una sola página HTML (CSS/JS vanilla, mobile-first).
- Sin base de datos: cada trabajo vive en `data/jobs/<job_id>/` con un `status.json`.

## Requisitos
- Docker y Docker Compose.

## Puesta en marcha
```bash
docker compose up --build
# abrir http://localhost:8000
```

## Tests
```bash
docker compose run --rm web pytest -q
```

## Variables de entorno
| Variable      | Por defecto | Descripción                              |
|---------------|-------------|------------------------------------------|
| `JOBS_DIR`    | `data/jobs` | Carpeta de trabajos                      |
| `MAX_FILES`   | `20`        | Máximo de archivos por envío             |
| `MAX_FILE_MB` | `100`       | Tamaño máximo por archivo (MB)           |
| `FONT_FILE`   | (imagen)    | Ruta a DejaVuSans-Bold.ttf                |

## Documentación del proyecto
Especificaciones, tareas y log de requisitos: `odd/tasks/mvp-video-inmobiliario.md`.
