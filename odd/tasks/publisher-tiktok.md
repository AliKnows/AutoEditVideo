# Propuesta ODD — Publisher TikTok como borrador

Esta especificación fue aprobada para ejecución por el usuario. La fuente ODD
principal `mvp-video-inmobiliario.md` está montada sin permiso de escritura en
este entorno, así que se mantiene esta adición separada para incorporarla allí
cuando el archivo principal sea editable.

## S16 — Servicio publisher para borradores de TikTok

Cita: “Quiero enviarlos como BORRADOR a TikTok” y “No mezcles la publicación
con el render. El publisher consume el editor por HTTP”.

- CA16.1 — Servicio FastAPI independiente en `publisher/`, Dockerfile propio y OpenAPI.
- CA16.2 — Login Kit conecta cuenta TikTok y callback valida `state`.
- CA16.3 — Credenciales por entorno; tokens OAuth cifrados y persistentes.
- CA16.4 — El publisher consulta estado y MP4 del editor por HTTP y usa
  `X-Observa1-Api-Key` cuando el editor lo requiere.
- CA16.5 — API de publicación recibe `job_id` y descripción; conserva esta para
  copiar, responde `202` y expone estados `queued`, `uploading`, `processing`,
  `sent_to_inbox` o `error`.
- CA16.6 — Usa TikTok Content Posting API con `video.upload`, modo borrador;
  no usa Direct Post ni automatización de navegador.
- CA16.7 — Carga y consulta de estado en segundo plano; idempotencia por `job_id`,
  reintentos limitados y errores claros.
- CA16.8 — API key requerida en todas las rutas excepto health y callback;
  connect requiere clave de administrador.
- CA16.9 — Tests con mocks, Docker Compose y README con `.env.example` y OpenAPI.

## T16 — OAuth TikTok (fase 2)

- Alcance: Login Kit con `user.info.basic,video.upload`; state de un uso; token
  exchange/refresh; token cifrado con Fernet en SQLite persistente.
- Endpoints: `/health`, `/tiktok/connect`, `/tiktok/callback`.
- Configuración: `publisher/.env` con `TIKTOK_CLIENT_KEY`,
  `TIKTOK_CLIENT_SECRET`, `TIKTOK_REDIRECT_URI`, `PUBLISHER_API_KEY`,
  `TOKEN_ENCRYPTION_KEY` y opcionalmente `OBSERVA1_API_KEY`.
- Prueba manual: autorizar Target User y verificar conexión sin exponer tokens.

## Estado por fase

- Fase 2 OAuth: implementada con cuenta `open_id`, scopes, expiraciones y refresh rotado; pruebas mock locales.
- Fase 3 draft upload: implementada en código y cubierta con mocks; carga contra TikTok y aprobación externa pendientes.
- Prueba Docker/VPS: pendiente por falta de daemon local y acceso al VPS.

## T17 — Hardening de secretos y despliegue

- Especificación: S16 (CA16.3, CA16.8).
- Alcance: validar configuración al arranque; excluir `.env` del contexto Docker;
  ejecutar como usuario no root; restringir SQLite; ligar el puerto al loopback;
  cifrar tokens con Fernet y permitir revocación/desconexión autenticada.
- Verificación local: `publisher/test_app.py` (5 pruebas); Compose config con
  `.env` temporal de valores no funcionales; compilación Python.
- Pendiente: build/arranque Docker sin daemon; integración TikTok sin credenciales
  y aprobación de scope.

## T18 — Content Posting API `FILE_UPLOAD` draft

- Especificación: S16 (CA16.4–CA16.7).
- Alcance: consumir el generador por HTTP usando `job_id`; validar MP4/MOV con
  `ffprobe`; validar límites oficiales; inicializar únicamente
  `/v2/post/publish/inbox/video/init/`; transferir chunks ordenados; persistir
  `publish_id`, open_id, estado, resultado y texto opcional para copiar; consultar
  estados oficiales; idempotencia por cuenta y job; recuperar trabajos al reiniciar.
- Verificación: pruebas de chunks, OAuth, SQLite, mock del generador y flujo mock
  de `SEND_TO_USER_INBOX`; suite Publisher local.
- Pendiente externo: prueba real requiere Client Key/Secret de entorno elegido,
  redirect registrado, Content Posting API y `video.upload` aprobado/consentido.

## T19 — Integración de UI y despliegue del Publisher

- Especificación: S16 (CA16.4–CA16.9), más UI de selección de videos listos,
  selección de cuenta, confirmación de envío y seguimiento de borradores.
- Alcance: proxy del editor al Publisher con clave solo server-side; sesión
  administrativa monousuario en cookie `HttpOnly`; listado de videos completados;
  conexión OAuth en ventana aparte; envío y seguimiento del borrador desde la UI.
- Despliegue: red Docker externa compartida entre Compose del editor y Publisher,
  puertos locales para reverse proxy, healthchecks y guía VPS reproducible.
- Verificación: pruebas del proxy, sesión, selección de video y flujo UI con mocks;
  Docker/VPS/TikTok real quedan separados como verificaciones de entorno.
- Estado: UI/proxy implementados; 9 pruebas nuevas de UI/proxy y 9 pruebas de
  rutas de editor pasan. Publisher sigue con 26 pruebas pasando. Docker daemon,
  credenciales raíz configuradas y acceso VPS/TikTok real pendientes.
