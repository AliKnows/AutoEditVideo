# Video Inmobiliario — MVP

Genera, de forma automática, un video publicitario vertical **9:16** de 30 a 60 segundos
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
| `OBSERVA1_API_KEY` | —                 | API key para clientes internos; la UI usa sesión administrativa same-origin |
| `CORS_ORIGINS`   | —                   | Orígenes permitidos separados por comas            |
| `VIDEO_CRF`      | `26`                | Calidad/compresión H.264 (mayor = más compacto)    |
| `AI_PROVIDER`    | `none`              | Opcional: `none`, `gemini` o `openai_compatible`   |
| `GEMINI_API_KEY` | —                   | Clave API de Google AI Studio (cuando `gemini`)    |
| `GEMINI_MODEL`   | `gemini-2.5-flash`  | Modelo Gemini para generar guion desde el Contexto |
| `AI_API_KEY`     | —                   | Clave API OpenAI-compatible (OpenRouter/Groq/etc.) |
| `AI_BASE_URL`    | OpenAI v1           | Endpoint base para `openai_compatible`             |
| `AI_MODEL`       | `gpt-4o-mini`       | Nombre del modelo para `openai_compatible`         |
| `BUFFER_API_KEY` | —                   | Clave de API de Buffer para publicaciones          |
| `BUFFER_BASE_URL`| `https://api.bufferapp.com/1` | URL base de la API de Buffer              |

## Publisher de Buffer (TikTok)

La UI permite iniciar sesión como operador, conectar Buffer, seleccionar un canal de TikTok, elegir un video terminado y enviarlo para publicación programada o en cola automática. El navegador se comunica con el editor; el editor llama al Publisher dentro de la red Docker y mantiene `PUBLISHER_API_KEY` y `BUFFER_API_KEY` en el backend. La sesión usa una cookie `HttpOnly` firmada y no crea cuentas internas.

Para activar la integración, copia `.env.example` a `.env` en la raíz y `publisher/.env.example` a `publisher/.env`. Usa el mismo `PUBLISHER_API_KEY` en ambos archivos; `OBSERVA1_API_KEY` debe coincidir en la raíz y `publisher/.env`. Define también `PUBLISHER_UI_PASSWORD` y `PUBLISHER_UI_SESSION_SECRET` aleatorios en el `.env` raíz. Completa `BUFFER_API_KEY` en ambos archivos. Ambos `.env` son locales y no se versionan.

El Compose raíz crea la red Docker `observa1_internal`; el Compose de Publisher se une a ella y resuelve el generador como `http://web:8000`. Arranca primero `docker compose up -d --build` y luego `docker compose -f publisher/docker-compose.yml up -d --build`. Los puertos del host quedan ligados a loopback para el reverse proxy.

El envío utiliza la API de Buffer como intermediario para publicar en TikTok. El video se sube a Buffer como recurso multimedia y se crea una publicación (cola automática o programada). Consulta [publisher/README.md](publisher/README.md) para el runbook de VPS, configuración de Buffer, backups y recuperación.

## Documentación del proyecto
Especificaciones, tareas y log de requisitos: `odd/tasks/mvp-video-inmobiliario.md`.

## API
- Interfaz versionada: `/api/v1`
- Compatibilidad conservada: `/api`
- Estado y configuración: `/health`, `/health/ready`, `/api/v1/config`
- Documentación interactiva: `/docs`
- Contrato OpenAPI: `/openapi.json`
- Buffer: panel en la página principal; proxy interno bajo `/api/buffer`

Informe de auditoría y arquitectura: `AUDITORIA_ARQUITECTURA.md`.
