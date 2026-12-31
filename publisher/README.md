# TikTok Publisher — borradores y publicación directa

Servicio FastAPI separado. El generador conserva los videos en `JOBS_DIR`; el Publisher consulta su API por HTTP, valida y transfiere el MP4 a TikTok con `FILE_UPLOAD`. Admite dos modos:

- **Borrador** (`video.upload`): envía el video a TikTok Inbox; el usuario revisa y termina la publicación desde la aplicación TikTok.
- **Publicación directa** (`video.publish`): consulta Query Creator Info antes de cada envío, valida privacidad/interacciones/duración y publica con `POST /v2/post/publish/video/init/`. Requiere que la app tenga `video.publish` aprobado; antes de superar la auditoría de TikTok las publicaciones directas pueden quedar limitadas a `SELF_ONLY` (privado).

## Variables de entorno

Compose carga únicamente `publisher/.env`. No se copia a la imagen. En todos los entornos son obligatorias `ENVIRONMENT`, `TIKTOK_CLIENT_KEY`, `TIKTOK_CLIENT_SECRET`, `TIKTOK_REDIRECT_URI`, `PUBLISHER_API_KEY` y `TOKEN_ENCRYPTION_KEY`.

| Variable | Uso |
| --- | --- |
| `ENVIRONMENT` | `development`, `test` o `production`; el ejemplo usa production. |
| `DEBUG` | Opcional; debe ser `false` en production. |
| `TIKTOK_CLIENT_KEY` | Client Key de la aplicación registrada en TikTok. |
| `TIKTOK_CLIENT_SECRET` | Secreto de la aplicación; solo backend. |
| `TIKTOK_REDIRECT_URI` | URL exacta registrada en TikTok; HTTPS en production. |
| `TIKTOK_OAUTH_SCOPES` | Opcional; permisos separados por comas. Por defecto `video.upload,video.publish`. |
| `PUBLISHER_API_KEY` | Clave aleatoria, mínimo 32 caracteres, para rutas administrativas. |
| `TOKEN_ENCRYPTION_KEY` | Clave Fernet estable usada para cifrar tokens OAuth. |
| `PUBLISHER_DATABASE` | Opcional; ruta SQLite, por defecto `/data/publisher.sqlite3`. |
| `EDITOR_BASE_URL` | API interna del generador; por defecto `http://web:8000` en la red Docker compartida. |
| `OBSERVA1_API_KEY` | Opcional; debe coincidir con la clave configurada en el generador. |

`DATABASE_URL` pertenece a la configuración del editor y no se usa aquí: el publisher ya usa SQLite mediante `PUBLISHER_DATABASE`. No se deben compartir ni intercambiar estas configuraciones.

## Secretos y respaldo

```bash
cd /ruta/al/proyecto
umask 077
cp .env.example .env

cd /ruta/al/proyecto/publisher
cp .env.example .env
python -c 'import secrets; print("PUBLISHER_API_KEY=" + secrets.token_urlsafe(48))'
python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())'
python -c 'import secrets; print("PUBLISHER_UI_PASSWORD=123456"); print("PUBLISHER_UI_SESSION_SECRET=" + secrets.token_urlsafe(48)); print("OBSERVA1_API_KEY=" + secrets.token_urlsafe(48))'
chmod 600 ../.env .env
```

Usa `PUBLISHER_API_KEY` idéntica en ambos `.env`; pega la clave Fernet como `TOKEN_ENCRYPTION_KEY`. Coloca `PUBLISHER_UI_PASSWORD` (por defecto `123456`, mínimo 6 caracteres), `PUBLISHER_UI_SESSION_SECRET` (mínimo 32 bytes aleatorios) y `OBSERVA1_API_KEY` solo en el `.env` raíz; copia `OBSERVA1_API_KEY` a `publisher/.env`. No pongas las claves en la línea de comandos ni en el historial del shell. Completa credenciales TikTok y callback HTTPS solo en `publisher/.env`. Mantén copias cifradas y fuera del VPS de ambos `.env` y de la base de datos. La clave Fernet no se puede regenerar si hay tokens cifrados: perderla vuelve esos tokens irrecuperables. Para rotarla, primero revoca/desconecta la cuenta con la clave anterior y vuelve a autorizarla después de instalar la clave nueva. No sobrescribas la clave antes de esa migración.

La carpeta `publisher/data` debe quedar con modo `0700` y SQLite con `0600`. El contenedor corre como UID/GID 10001, así que en Linux prepara el volumen con:

```bash
sudo install -d -o 10001 -g 10001 -m 0700 /ruta/al/proyecto/publisher/data
```

Para un respaldo coherente con servicio activo, detén el contenedor y copia `publisher/data/publisher.sqlite3` junto al `.env` protegido; almacena ambas copias cifradas y fuera del host. Recupera ambos archivos juntos, conserva los permisos y vuelve a iniciar. Restaurar solo SQLite sin la misma clave Fernet no permite leer los tokens.

## Desarrollo local

1. En TikTok for Developers registra Login Kit y Content Posting API. Solicita `video.upload` para borradores y `video.publish` si vas a usar publicación directa (activa Direct Post en el portal de la app). Ajusta `TIKTOK_OAUTH_SCOPES` a los permisos aprobados. TikTok debe aprobar el producto/scope y la cuenta debe otorgar consentimiento; este código no implica esa aprobación. El flujo OAuth usa PKCE (`code_challenge` S256 y `code_verifier` de un solo uso ligado al `state`).
2. Registra exactamente el valor de `TIKTOK_REDIRECT_URI` en la aplicación.
3. Crea `publisher/.env` según el bloque de secretos y ajusta `ENVIRONMENT=development` si el callback local usa HTTP. No uses esa excepción en production. Mantén `EDITOR_BASE_URL=http://web:8000` para la red Docker compartida.
4. Crea el volumen con dueño `10001:10001` y modo `0700`:

   ```bash
   sudo install -d -o 10001 -g 10001 -m 0700 publisher/data
   ```

5. Desde la raíz, arranca primero el generador. Su Compose crea la red `observa1_internal`. Luego inicia el Publisher, que se conecta a esa red externa:

   ```bash
   docker compose up -d --build
   docker compose -f publisher/docker-compose.yml up -d --build
   ```

   El puerto está publicado solo en `127.0.0.1:8100`; Swagger local queda en `http://127.0.0.1:8100/docs`.

`GET /health` no requiere autenticación. `GET /tiktok/connect`, `GET /tiktok/connection`, `POST /tiktok/disconnect`, `GET /tiktok/creator-info`, `POST /tiktok/upload-draft` y `POST /tiktok/upload-direct` requieren el header `X-Publisher-Api-Key`. El callback `/tiktok/callback` es público para que TikTok pueda devolver el código, valida `state` de un solo uso con su `code_verifier` PKCE y nunca retorna tokens. Disconnect revoca el access token con TikTok y luego borra el registro local.

## Enviar desde la interfaz del generador

La interfaz tiene un panel TikTok que usa una sesión administrativa de un solo operador. Configura `PUBLISHER_UI_PASSWORD` y `PUBLISHER_UI_SESSION_SECRET` en el `.env` de la raíz. La cookie de sesión es `HttpOnly`, `SameSite=Strict` y en `ENVIRONMENT=production` requiere HTTPS. El navegador nunca recibe `PUBLISHER_API_KEY` ni tokens OAuth.

En el panel, inicia sesión, pulsa **Conectar o reautorizar TikTok**, autoriza la aplicación en la ventana emergente, elige una cuenta y un video terminado, y sigue el estado.

- **Borrador (`video.upload`)**: pulsa **Enviar a TikTok como borrador**. `DRAFT_UPLOADED` significa que TikTok lo envió al Inbox; no significa publicación. El usuario termina la publicación desde la aplicación TikTok.
- **Publicación directa (`video.publish`)**: el panel consulta la cuenta y muestra su apodo/usuario, niveles de privacidad permitidos, interacciones disponibles y duración máxima. Escribe el caption, elige privacidad e interacciones, marca el consentimiento explícito y pulsa **Publicar directamente en TikTok**. El Publisher vuelve a consultar Query Creator Info justo antes de inicializar para no usar opciones obsoletas. `PUBLISHED` indica que TikTok confirmó `PUBLISH_COMPLETE`.

## Enviar un video generado por API

Después de que el generador devuelva `status: done`, envía su `job_id` al Publisher. El Publisher vuelve a consultar el estado y descarga el MP4 desde la ruta interna del generador; no se debe enviar una ruta arbitraria ni un video desde el navegador.

```bash
read -rsp 'Publisher API key: ' PUBLISHER_API_KEY; printf '\n'
curl -X POST http://127.0.0.1:8100/tiktok/upload-draft \
  -H "X-Publisher-Api-Key: ${PUBLISHER_API_KEY}" \
  -H 'Content-Type: application/json' \
  -d '{"job_id":"UUID_V4_DEL_GENERADOR","description":"Texto opcional para copiar al terminar el borrador"}'
unset PUBLISHER_API_KEY
```

La respuesta `202` incluye `draft_job_id`. Consulta `GET /tiktok/jobs/{draft_job_id}` con el mismo header. Los estados Publisher son `PENDING`, `VALIDATING`, `INITIALIZING`, `UPLOADING`, `PROCESSING`, `DRAFT_UPLOADED`, `PUBLISHED_BY_USER`, `PUBLISHED`, `REQUIRES_REAUTHORIZATION` o `FAILED`. Solo `DRAFT_UPLOADED` significa que TikTok informó `SEND_TO_USER_INBOX`; no significa que el video ya se publicó. En modo directo, `PUBLISH_COMPLETE` se muestra como `PUBLISHED`; en borrador, como `PUBLISHED_BY_USER`.

Para publicación directa, consulta primero `GET /tiktok/creator-info?open_id=...` (mismo header) y envía:

```bash
curl -X POST http://127.0.0.1:8100/tiktok/upload-direct \
  -H "X-Publisher-Api-Key: ${PUBLISHER_API_KEY}" \
  -H 'Content-Type: application/json' \
  -d '{"job_id":"UUID_V4_DEL_GENERADOR","title":"Casa en venta","privacy_level":"SELF_ONLY","disable_comment":false,"disable_duet":true,"disable_stitch":false}'
```

`privacy_level` debe estar entre los `privacy_level_options` devueltos por TikTok; si la cuenta tiene desactivados comentarios, duetos o stitch, las opciones correspondientes deben enviarse desactivadas. El Publisher repite la consulta de creator info dentro del worker antes de llamar a `video/init/` y rechaza el envío si la privacidad, interacciones o duración ya no son válidas.

`description` es opcional y se conserva en el historial como texto de apoyo. La inicialización oficial de un video draft solo recibe `source_info`; el Publisher no afirma que haya enviado una descripción/caption a TikTok.

La repetición del mismo `job_id` para la misma cuenta devuelve la operación existente y no vuelve a inicializar una carga; un mismo video no puede registrarse a la vez como borrador y como publicación directa para la misma cuenta. El historial ofrece reintento solo si el worker persistió que el fallo ocurrió antes de empezar la inicialización remota. Si la inicialización pudo llegar a TikTok, el reintento queda bloqueado y se debe revisar el estado en TikTok para evitar duplicados.

El Publisher valida contenedor, códec, resolución, frecuencia, duración, tamaño y contenido con `ffprobe`. Descarga al temporal por streaming y lo elimina al terminar. TikTok documenta MP4/MOV/WebM, H.264/H.265/VP8/VP9, 23–60 FPS, lados de 360–4096 píxeles, hasta 10 minutos y 4 GB. La implementación admite MP4/MOV, que son los contenedores del generador actual.

TikTok requiere chunks de 5–64 MiB, un chunk único si el video es menor a 5 MiB, máximo 1.000 chunks y hasta 128 MiB para el último chunk. El Publisher envía los chunks en orden, espera `206` intermedio y `201` final, y no registra el `upload_url` temporal.

La ruta de detalle `GET /tiktok/jobs/{draft_job_id}` incluye `status_history`. La cola y ese historial viven en SQLite. Al reiniciar, los trabajos sin inicialización remota vuelven a la cola; si ya hay `publish_id`, el servicio consulta el estado y no vuelve a inicializar. Una operación interrumpida durante una respuesta ambigua de inicialización se marca fallida para que el propietario revise TikTok, sin reintento que pueda duplicar el borrador.

La identidad disponible en esta arquitectura es el `open_id` que devuelve TikTok. El editor no implementa cuentas ni usuarios internos; la interfaz está protegida por una contraseña administrativa de un solo operador. No se atribuye un `user_id` humano ni se presenta esta API como multiusuario.

## Despliegue en Hostinger VPS

La guía completa está en [deploy/HOSTINGER_VPS.md](../deploy/HOSTINGER_VPS.md). El repositorio incluye:

- `scripts/bootstrap-hostinger-vps.sh`: prepara Ubuntu/Debian en la VPS, instala Docker/Compose, crea `/opt/AutoEditVideo` y genera los `.env` con secretos aleatorios sin sobrescribir archivos existentes.
- `scripts/validate_vps_env.py`: valida ambos `.env` antes de desplegar (producción, HTTPS, scopes, claves coincidentes, Fernet y dominio).
- `scripts/deploy-remote.sh`: construye y levanta generador, Publisher y Proxy Caddy opcional, y verifica `/health/ready` y `/health`.
- `scripts/deploy-from-local.sh`: despliegue manual por SSH/rsync desde tu equipo.
- `.github/workflows/deploy.yml`: despliegue automático tras **CI Tests** en `main` (o manual con `workflow_dispatch`).
- `docker-compose.proxy.yml` + `deploy/Caddyfile`: Caddy con HTTPS automático y `/tiktok/callback` enrutado al Publisher, activable con `DOMAIN` y `ENABLE_CADDY_PROXY=true` en el `.env` raíz.

En la VPS, los `.env` no se sincronizan desde Git: deben existir en `/opt/AutoEditVideo/.env` y `/opt/AutoEditVideo/publisher/.env` con `chmod 600`. El bootstrap los crea y sincroniza `PUBLISHER_API_KEY`, `OBSERVA1_API_KEY` y `TOKEN_ENCRYPTION_KEY`; solo hay que completar las credenciales de TikTok y el dominio. Si TikTok aún no aprobó Direct Post, usa `TIKTOK_OAUTH_SCOPES=video.upload`.

## Pruebas y límites verificados

Las pruebas unitarias se ejecutan con `uv run --with-requirements publisher/requirements.txt --with pytest pytest -q publisher`. No publican videos reales. La aprobación de `video.upload`/`video.publish` y cualquier carga real requieren credenciales, app aprobada y cuenta autorizada; no se han afirmado como probadas.

`ENVIRONMENT` controla las validaciones del servicio, no cambia endpoints ni convierte credenciales. Para Sandbox y Production usa la Client Key/Secret que TikTok asignó a cada entorno y consérvalas separadas. Este código no detecta ni intercambia credenciales automáticamente; la disponibilidad de Content Posting API en Sandbox se debe verificar en el portal.

TikTok documenta `state` como defensa CSRF, rotación de refresh token, `video.upload` para drafts, `SEND_TO_USER_INBOX` como disponibilidad en inbox y un máximo de cinco borradores pendientes por usuario en 24 horas. Referencias vigentes: [Login Kit Web](https://developers.tiktok.com/docs/en/login-kit-web), [Upload a Video as a Draft](https://developers.tiktok.com/docs/en/content-posting-api-reference-upload-video), [Transfer Media Files](https://developers.tiktok.com/docs/en/content-posting-api-media-transfer-guide), [Send a Video File to TikTok](https://developers.tiktok.com/docs/en/content-posting-api-reference-send-video-file), [Media Requirements](https://developers.tiktok.com/docs/en/content-posting-api-media-requirements), [Get Post Status](https://developers.tiktok.com/docs/en/content-posting-api-reference-get-video-status).
