# Video Inmobiliario — MVP

Genera, de forma automática, un video publicitario vertical **9:16** de 1 a 2 minutos
para ventas inmobiliarias a partir de imágenes y/o videos + una descripción de
texto. El formulario permite elegir la duración objetivo y repite escenas si hace
falta material. Pensado para usarse cómodamente desde el celular.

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
| Variable         | Por defecto         | Descripción                                        |
|------------------|---------------------|----------------------------------------------------|
| `JOBS_DIR`       | `data/jobs`         | Carpeta de trabajos                                |
| `MAX_FILES`      | `20`                | Máximo de archivos por envío                       |
| `MAX_FILE_MB`    | `100`               | Tamaño máximo por archivo (MB)                     |
| `FONT_FILE`      | (imagen)            | Ruta a DejaVuSans-Bold.ttf                         |
| `OBSERVA1_API_KEY` | —                 | Si se configura, exige `X-Observa1-Api-Key`       |
| `CORS_ORIGINS`   | —                   | Orígenes permitidos separados por comas            |
| `VIDEO_CRF`      | `26`                | Calidad/compresión H.264 (mayor = más compacto)    |
| `AI_PROVIDER`    | `none`              | Opcional: `none`, `gemini` o `openai_compatible`   |
| `GEMINI_API_KEY` | —                   | Clave API de Google AI Studio (cuando `gemini`)    |
| `GEMINI_MODEL`   | `gemini-2.5-flash`  | Modelo Gemini para generar guion desde el Contexto |
| `AI_API_KEY`     | —                   | Clave API OpenAI-compatible (OpenRouter/Groq/etc.) |
| `AI_BASE_URL`    | OpenAI v1           | Endpoint base para `openai_compatible`             |
| `AI_MODEL`       | `gpt-4o-mini`       | Nombre del modelo para `openai_compatible`         |

## Documentación del proyecto
Especificaciones, tareas y log de requisitos: `odd/tasks/mvp-video-inmobiliario.md`.

## API
- Interfaz versionada: `/api/v1`
- Compatibilidad conservada: `/api`
- Estado y configuración: `/health`, `/health/ready`, `/api/v1/config`
- Documentación interactiva: `/docs`
- Contrato OpenAPI: `/openapi.json`

Informe de auditoría y arquitectura: `AUDITORIA_ARQUITECTURA.md`.
