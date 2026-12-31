# AGENTS.md — Video Inmobiliario (Generador + Publisher TikTok)

Guía para agentes/desarrolladores que trabajen en este repositorio.

## Objetivo
Recibir imágenes y/o videos + formulario/descripción de una propiedad y generar
automáticamente un video publicitario vertical **9:16** de **30–60 s** con
escenas animadas, frases promocionales, contacto persistente y guion legible
derivado del contexto (con IA opcional y respaldo local determinista).

La aplicación también permite:
- Persistir propiedades, archivos y trabajos de video en SQLite.
- Enviar un video generado a **TikTok como borrador** (`video.upload`) o
  **publicarlo directamente** (`video.publish`) mediante una app aprobada.
- Mantener **Buffer** visible en la UI como “En espera” mientras no haya
  credenciales válidas; no es el flujo activo.

## Proceso (ODD)
- La especificación viva principal está en
  `odd/tasks/mvp-video-inmobiliario.md` (Specs S1–S15, Tasks T1–T17, Log L1–L14).
- El anexo base del Publisher TikTok está en `odd/tasks/publisher-tiktok.md`
  (S16 y Tasks T16–T19, orientado inicialmente a borradores). La ampliación
  vigente a PKCE y publicación directa quedó registrada en L14 de la
  especificación principal y en esta guía.
- Antes de tocar código, consulta el documento y cita la Spec/Tarea aplicable.
- Test primero (rojo → verde → refactor) donde exista test determinista.
- Usa mocks para servicios externos (TikTok, Buffer, IA); no inventes respuestas
  ni afirmes verificaciones reales sin credenciales y ejecución comprobada.
- Commits de ~400 líneas cambiadas como máximo.
- No debilites validaciones de seguridad ni expongas secretos/tokens en HTML,
  logs, respuestas o documentación. No sobrescribas cambios locales ajenos.

## Arquitectura (“armado por órganos”)
El sistema son dos servicios FastAPI independientes que comparten red Docker;
el navegador nunca habla directo con el Publisher ni con TikTok.

### 1. Generador/editor (`app/`)
Monolito modular:
```
app/main.py          Rutas FastAPI, validación de subida, worker de jobs,
                     healthchecks, /api y /api/v1, clave de API/sesión UI
app/config.py        Configuración por entorno (Settings)
app/models.py        Contratos Pydantic públicos y OpenAPI
app/models_db.py     Modelos ORM: propiedades, archivos, trabajos_video
app/database.py      Engine/sesiones SQLAlchemy y creación de tablas
app/repositories.py  Acceso a datos de propiedades/archivos/trabajos
app/propiedades.py   CRUD/filtros de propiedades (/api/v1/propiedades)
app/jobs.py          Estado en disco + cola de un solo worker y recuperación
app/script.py        Escenas, frases, campos promocionales y guion con IA/local
app/render.py        FFmpeg/ffprobe: 9:16, zoom, overlays, contacto, debug
app/tiktok.py        Sesión monousuario y proxy autenticado al Publisher
app/buffer.py        Proxy Buffer heredado (flujo en espera)
app/static/index.html Única página mobile-first (CSS/JS vanilla)
```
Reglas:
- `render.py` no importa FastAPI y no conoce HTTP/cola.
- Los trabajos viven en `JOBS_DIR` (estado JSON + archivos + MP4); la DB de
  propiedades no reemplaza la cola de trabajos.
- El video final se valida por UUID y ruta relativa al job; nunca aceptes rutas
  arbitrarias ni archivos que no sean de un trabajo terminado.
- `/api/v1` es la interfaz versionada; `/api` se mantiene por compatibilidad.

### 2. Publisher TikTok (`publisher/`)
Servicio FastAPI separado, sin sesión de usuario propia; el editor lo invoca
server-side con `X-Publisher-Api-Key`:
```
publisher/app.py             OAuth con PKCE, tokens, cola/worker, rutas admin,
                             creator info, draft/direct y endpoints Buffer
publisher/content_posting.py Cliente TikTok: validación ffprobe, chunks,
                             inbox/draft, Direct Post y polling de estado
publisher/store.py           SQLite propio: tokens Fernet, oauth_states con
                             code_verifier, jobs/eventos y publicaciones Buffer
publisher/buffer_client.py   Cliente Buffer GraphQL
publisher/buffer_service.py  Lógica de publicación Buffer (en espera)
publisher/buffer_models.py   Modelos Buffer
```
Responsabilidades clave:
- **OAuth TikTok:** PKCE S256; `state` + `code_verifier` de un solo uso en
  SQLite; refresh token rotado persistido y cifrado con Fernet.
- **Scopes:** `TIKTOK_OAUTH_SCOPES` configurable (por defecto
  `video.upload,video.publish`). Borrador exige `video.upload`; Direct Post
  exige `video.publish`.
- **Borrador:** `POST /tiktok/upload-draft` + `/v2/post/publish/inbox/video/init/`
  (`FILE_UPLOAD`). `DRAFT_UPLOADED` = enviado al Inbox, no publicado.
- **Direct Post:** `GET /tiktok/creator-info` y `POST /tiktok/upload-direct`;
  consulta Query Creator Info antes de cada publicación, valida privacidad,
  interacciones y duración máxima, y llama a `POST /v2/post/publish/video/init/`.
  `PUBLISHED` = `PUBLISH_COMPLETE`. Antes de auditoría puede limitarse a
  `SELF_ONLY`.
- El Publisher descarga el MP4 desde `EDITOR_BASE_URL` usando el `job_id`
  terminado; no recibe videos del navegador.
- Idempotencia por `(open_id, editor job_id)`: un mismo video no puede ser a la
  vez borrador y directo para la misma cuenta. Reintento solo si el fallo fue
  anterior a la inicialización remota (`retry_safe`).
- Cada servicio tiene su SQLite: no compartas `DATABASE_URL` con
  `PUBLISHER_DATABASE` ni mezcles datos del editor con tokens OAuth.
- Buffer conserva tablas/rutas/UI, pero no debe reactivarse como flujo activo
  ni reintentar credenciales inválidas sin decisión y credenciales nuevas.

### 3. Infraestructura y pruebas
```
Dockerfile / publisher/Dockerfile       Imágenes runtime separadas
docker-compose.yml                      Generador; red observa1_internal
publisher/docker-compose.yml            Publisher unido a la red externa
.github/workflows/ci-tests.yml          Pruebas + build/arranque Compose en CI
.github/workflows/deploy.yml            Deploy VPS tras CI exitoso en main
tests/                                  Suite del generador (determinista)
publisher/test_*.py                     Suite del Publisher (mocks)
tests/assets/, music/, data/            Assets; data/ y publisher/data/ ignorados
```
- En este entorno local puede usarse **Podman rootless** con
  `DOCKER_HOST=unix:///run/user/1000/podman/podman.sock`; no asumas daemon
  Docker root disponible.
- CI ejecuta ambas suites, valida/levanta ambos Compose con `.env` ficticios y
  valida `docker-compose.proxy.yml`.
- El deploy sincroniza a `/opt/AutoEditVideo` sin `.git`, `.env` ni datos,
  ejecuta `scripts/deploy-remote.sh`, que valida ambos `.env` con
  `scripts/validate_vps_env.py` (producción, callback HTTPS, scopes, claves
  coincidentes y Fernet), prepara `publisher/data` con UID/GID
  `10001:10001` y `0700`, construye/levanta servicios y verifica
  `/health/ready` y `/health`.
- Para Hostinger VPS IaaS: `scripts/bootstrap-hostinger-vps.sh` instala
  Docker/Compose y genera `.env` iniciales; `scripts/deploy-from-local.sh`
  permite desplegar manualmente; `docker-compose.proxy.yml` + `deploy/Caddyfile`
  activan Caddy con HTTPS automático cuando `DOMAIN` y
  `ENABLE_CADDY_PROXY=true` están en el `.env` raíz. Guía:
  `deploy/HOSTINGER_VPS.md`. Los `.env` reales viven solo en la VPS y no se
  versionan ni sincronizan.

## Entorno y configuración
- Python 3.12 + FastAPI + uvicorn + SQLAlchemy 2.x (SQLite).
- FFmpeg/ffprobe para render y validación Publisher; DejaVu Sans Bold incluida.
- `httpx` para llamadas internas y APIs externas; `cryptography` en Publisher.
- Docker/Compose (o Podman rootless) para ejecución integrada.
- Variables relevantes:
  - Raíz `.env`: `ENVIRONMENT`, `OBSERVA1_API_KEY`, `WEB_BIND_HOST`,
    `WEB_PORT`, `DOMAIN`, `ENABLE_CADDY_PROXY`, `PUBLISHER_API_KEY`,
    `PUBLISHER_BASE_URL`, `PUBLISHER_UI_PASSWORD` (≥6),
    `PUBLISHER_UI_SESSION_SECRET` (≥32), `DATABASE_URL`,
    `AI_PROVIDER`/claves IA, `VIDEO_*`/`MUSIC_FILE` y `BUFFER_*` (Buffer en
    espera). El Compose raíz debe pasar esas variables al contenedor `web`.
  - `publisher/.env`: `ENVIRONMENT`, `DEBUG`, `TIKTOK_CLIENT_KEY`,
    `TIKTOK_CLIENT_SECRET`, `TIKTOK_REDIRECT_URI`, `TIKTOK_OAUTH_SCOPES`,
    `PUBLISHER_API_KEY`, `TOKEN_ENCRYPTION_KEY`, `PUBLISHER_DATABASE`,
    `EDITOR_BASE_URL`, `OBSERVA1_API_KEY` y `BUFFER_*`.
- `PUBLISHER_API_KEY` debe coincidir en raíz y Publisher; `OBSERVA1_API_KEY`
  debe coincidir si está definida. No hay valores reales en `.env.example`.
- Producción exige callback HTTPS y `DEBUG=false`; desarrollo puede usar HTTP
  local. Los `.env` y `publisher/data/` no se versionan.
- Nunca imprimas secretos, tokens, contraseñas, `upload_url` temporales ni
  cuerpos sensibles en logs, pruebas o respuestas al navegador.

## Ejecutar y probar
```bash
# Desde la raíz, con Docker/Compose (o DOCKER_HOST apuntando a Podman rootless)
docker compose up -d --build
docker compose -f publisher/docker-compose.yml up -d --build

# Salud y documentación
curl -fsS http://127.0.0.1:8000/health/ready
curl -fsS http://127.0.0.1:8100/health
# http://localhost:8000  y  http://127.0.0.1:8100/docs

# Pruebas del generador
pytest -q tests                      # o .venv/bin/pytest -q tests

# Pruebas del Publisher
(cd publisher && ../.venv/bin/python -m pytest -q)

# Validaciones rápidas
docker compose config -q
docker compose -f publisher/docker-compose.yml config -q
```

Para TikTok real: autoriza una cuenta desde la UI con **Conectar o reautorizar
TikTok**, confirma que la app tenga los scopes aprobados y no presentes pruebas
mock como cargas reales verificadas. Para Direct Post sin `video.publish`
aprobado, usa temporalmente `TIKTOK_OAUTH_SCOPES=video.upload` y reautoriza al
aprobarse el permiso.
