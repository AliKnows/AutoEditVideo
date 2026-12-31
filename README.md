# Video Inmobiliario — MVP

Genera, de forma automática, un video publicitario vertical **9:16** de 30 a 60 segundos
para ventas inmobiliarias a partir de imágenes y/o videos + una descripción de
texto. El formulario permite elegir la duración objetivo y repite escenas si hace
falta material. Pensado para usarse cómodamente desde el celular.

- Backend: Python 3.12 + FastAPI + uvicorn.
- Procesamiento de video: FFmpeg / ffprobe.
- Frontend: una sola página HTML (CSS/JS vanilla, mobile-first).
- Persistencia: SQLite para propiedades/archivos/trabajos y los trabajos de video en `data/jobs/<job_id>/` con `status.json`.
- Publicación TikTok: servicio FastAPI separado en `publisher/` con SQLite propio y tokens OAuth cifrados.

## Requisitos
- Docker y Docker Compose (o Podman rootless con Compose).
- Para TikTok: credenciales de app con Login Kit y Content Posting API; los scopes deben estar aprobados por TikTok.

## Puesta en marcha
```bash
docker compose up -d --build
docker compose -f publisher/docker-compose.yml up -d --build

curl -fsS http://127.0.0.1:8000/health/ready
curl -fsS http://127.0.0.1:8100/health
# abrir http://localhost:8000
```

## Tests
```bash
pytest -q tests
(cd publisher && ../.venv/bin/python -m pytest -q)

# Alternativa con contenedores
docker compose run --rm web pytest -q
```

## Variables de entorno
| Variable         | Por defecto         | Descripción                                        |
|------------------|---------------------|----------------------------------------------------|
| `JOBS_DIR`       | `data/jobs`         | Carpeta de trabajos                                |
| `MAX_FILES`      | `20`                | Máximo de archivos por envío                       |
| `MAX_FILE_MB`    | `100`               | Tamaño máximo por archivo (MB)                     |
| `FONT_FILE`      | (imagen)            | Ruta a DejaVuSans-Bold.ttf                         |
| `ENVIRONMENT`    | `development`       | `development`, `test` o `production`; en VPS usar `production` |
| `WEB_BIND_HOST`  | `127.0.0.1`         | Interfaz de escucha del generador; detrás de proxy usar `127.0.0.1` |
| `WEB_PORT`       | `8000`              | Puerto HTTP público del generador                  |
| `DOMAIN`         | —                   | Dominio público sin `https://` para el proxy Caddy (opcional) |
| `ENABLE_CADDY_PROXY` | `false`         | Levanta Caddy con HTTPS automático en 80/443 en el deploy |
| `DATABASE_URL`   | `sqlite:///./data/properties.db` | Conexión SQLAlchemy de propiedades |
| `OBSERVA1_API_KEY` | —                 | API key para clientes internos; la UI usa sesión administrativa same-origin |
| `CORS_ORIGINS`   | —                   | Orígenes permitidos separados por comas            |
| `PUBLISHER_BASE_URL` | `http://publisher:8100` | URL interna del Publisher en la red Compose |
| `PUBLISHER_API_KEY` | —                 | Clave compartida con `publisher/.env`; solo backend |
| `PUBLISHER_UI_PASSWORD` | `123456`      | Contraseña del acceso de operador (mínimo 6 caracteres) |
| `PUBLISHER_UI_SESSION_SECRET` | —        | Secreto de cookie de sesión (mínimo 32 bytes aleatorios) |
| `VIDEO_CRF`      | `26`                | Calidad/compresión H.264 (mayor = más compacto)    |
| `AI_PROVIDER`    | `none`              | Opcional: `none`, `gemini` o `openai_compatible`   |
| `GEMINI_API_KEY` | —                   | Clave API de Google AI Studio (cuando `gemini`)    |
| `GEMINI_MODEL`   | `gemini-2.5-flash`  | Modelo Gemini para generar guion desde el Contexto |
| `AI_API_KEY`     | —                   | Clave API OpenAI-compatible (OpenRouter/Groq/etc.) |
| `AI_BASE_URL`    | OpenAI v1           | Endpoint base para `openai_compatible`             |
| `AI_MODEL`       | `gpt-4o-mini`       | Nombre del modelo para `openai_compatible`         |
| `BUFFER_API_KEY` | —                   | Clave de API de Buffer (apartado en espera)        |
| `BUFFER_BASE_URL`| `https://api.buffer.com` | URL base de la API de Buffer                 |

## Publisher de TikTok (borradores y publicación directa)

La UI permite iniciar sesión como operador, conectar una cuenta de TikTok mediante OAuth con PKCE, seleccionar una cuenta y un video terminado, y:

- enviarlo a la bandeja de entrada de TikTok como **borrador** con Content Posting API (`video.upload`), o
- **publicarlo directamente** (`video.publish`) tras consultar Query Creator Info, elegir privacidad e interacciones y confirmar el consentimiento explícito.

La publicación directa requiere que la app de TikTok tenga `video.publish` aprobado y Direct Post activado; hasta superar la auditoría de TikTok puede quedar limitada a visibilidad privada (`SELF_ONLY`). Los permisos OAuth se configuran con `TIKTOK_OAUTH_SCOPES` en `publisher/.env` (por defecto `video.upload,video.publish`). El navegador se comunica con el editor; el editor llama al Publisher dentro de la red Docker y mantiene `PUBLISHER_API_KEY` y los tokens OAuth en el backend. La sesión usa una cookie `HttpOnly` firmada y no crea cuentas internas.

El apartado de **Buffer** se conserva en la página como **En espera**: su interfaz está oculta mientras no haya credenciales válidas de Buffer (`BUFFER_API_KEY` y `BUFFER_ORGANIZATION_ID`). El flujo activo es TikTok directo (borrador o publicación directa).

Para activar la integración, copia `.env.example` a `.env` en la raíz y `publisher/.env.example` a `publisher/.env`. Usa el mismo `PUBLISHER_API_KEY` en ambos archivos; `OBSERVA1_API_KEY` debe coincidir en la raíz y `publisher/.env`. Define `PUBLISHER_UI_PASSWORD` (por defecto `123456`, mínimo 6 caracteres) y `PUBLISHER_UI_SESSION_SECRET` (mínimo 32 bytes aleatorios) en el `.env` raíz. Completa las credenciales de TikTok (`TIKTOK_CLIENT_KEY`, `TIKTOK_CLIENT_SECRET`, `TIKTOK_REDIRECT_URI`), opcionalmente `TIKTOK_OAUTH_SCOPES`, y `TOKEN_ENCRYPTION_KEY` en `publisher/.env`. Ambos `.env` son locales y no se versionan.

El Compose raíz crea la red Docker `observa1_internal`; el Compose de Publisher se une a ella y resuelve el generador como `http://web:8000`. Arranca primero `docker compose up -d --build` y luego `docker compose -f publisher/docker-compose.yml up -d --build`. Los puertos del host quedan ligados a loopback para el reverse proxy. Consulta [publisher/README.md](publisher/README.md) para el runbook de VPS, OAuth de TikTok, backups y recuperación.

## Despliegue en VPS (Hostinger IaaS)

La guía completa paso a paso está en [deploy/HOSTINGER_VPS.md](deploy/HOSTINGER_VPS.md). Resumen:

1. Crea una VPS Hostinger con Ubuntu 22.04/24.04 o Debian y accede por SSH como `root`.
2. Ejecuta el bootstrap una sola vez (instala Docker/Compose/rsync/python3, copia el repo en `/opt/AutoEditVideo`, crea directorios y genera `.env` con secretos aleatorios):

   ```bash
   curl -fsSL https://raw.githubusercontent.com/AliKnows/AutoEditVideo/main/scripts/bootstrap-hostinger-vps.sh \
     -o /tmp/bootstrap-hostinger-vps.sh
   sudo REPO_URL=https://github.com/AliKnows/AutoEditVideo.git bash /tmp/bootstrap-hostinger-vps.sh
   ```

3. Edita en la VPS `/opt/AutoEditVideo/.env` (`DOMAIN`, `ENABLE_CADDY_PROXY`, `PUBLISHER_UI_PASSWORD`) y `/opt/AutoEditVideo/publisher/.env` (`TIKTOK_CLIENT_KEY`, `TIKTOK_CLIENT_SECRET`, `TIKTOK_REDIRECT_URI=https://TU_DOMINIO/tiktok/callback`, `TIKTOK_OAUTH_SCOPES=video.upload`).
4. Configura en GitHub Actions los secretos `VPS_HOST`, `VPS_USER`, `VPS_SSH_KEY` y `VPS_KNOWN_HOSTS`.
5. Haz push a `main`: **CI Tests** valida pruebas y Compose; al pasar, **Deploy to VPS** sincroniza sin `.env` ni datos, valida la configuración de producción, construye/levanta generador, Publisher y proxy Caddy opcional, y verifica `/health/ready` y `/health`.

También puedes desplegar manualmente desde tu equipo:

```bash
VPS_HOST=IP_VPS VPS_USER=root SSH_KEY=~/.ssh/autoeditvideo_deploy ./scripts/deploy-from-local.sh
```

Los `.env` reales viven solo en la VPS y nunca se versionan ni sincronizan. Con `ENABLE_CADDY_PROXY=true`, Caddy publica el dominio con HTTPS automático y enruta `/tiktok/callback` al Publisher; si ya tienes Nginx/Apache en 80/443, déjalo en `false` y usa el ejemplo de proxy de la guía.

## Documentación del proyecto
Especificaciones, tareas y log de requisitos: `odd/tasks/mvp-video-inmobiliario.md`.

## API
- Interfaz versionada: `/api/v1`
- Compatibilidad conservada: `/api`
- Estado y configuración: `/health`, `/health/ready`, `/api/v1/config`
- Documentación interactiva: `/docs`
- Contrato OpenAPI: `/openapi.json`
- TikTok directo: panel en la página principal; proxy interno bajo `/api/tiktok`
- Buffer: apartado en espera en la página principal; proxy interno bajo `/api/buffer`

Informe de auditoría y arquitectura: `AUDITORIA_ARQUITECTURA.md`.
