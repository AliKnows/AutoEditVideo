# TikTok Publisher — cargas de borrador

Servicio FastAPI separado. El generador conserva los videos en `JOBS_DIR`; el Publisher consulta su API por HTTP, valida y transfiere el MP4 a TikTok Inbox con `FILE_UPLOAD`. No usa Direct Post. El usuario termina la publicación desde TikTok.

## Variables de entorno

Compose carga únicamente `publisher/.env`. No se copia a la imagen. En todos los entornos son obligatorias `ENVIRONMENT`, `TIKTOK_CLIENT_KEY`, `TIKTOK_CLIENT_SECRET`, `TIKTOK_REDIRECT_URI`, `PUBLISHER_API_KEY` y `TOKEN_ENCRYPTION_KEY`.

| Variable | Uso |
| --- | --- |
| `ENVIRONMENT` | `development`, `test` o `production`; el ejemplo usa production. |
| `DEBUG` | Opcional; debe ser `false` en production. |
| `TIKTOK_CLIENT_KEY` | Client Key de la aplicación registrada en TikTok. |
| `TIKTOK_CLIENT_SECRET` | Secreto de la aplicación; solo backend. |
| `TIKTOK_REDIRECT_URI` | URL exacta registrada en TikTok; HTTPS en production. |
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
python -c 'import secrets; print("PUBLISHER_UI_PASSWORD=" + secrets.token_urlsafe(32)); print("PUBLISHER_UI_SESSION_SECRET=" + secrets.token_urlsafe(48)); print("OBSERVA1_API_KEY=" + secrets.token_urlsafe(48))'
chmod 600 ../.env .env
```

Usa `PUBLISHER_API_KEY` idéntica en ambos `.env`; pega la clave Fernet como `TOKEN_ENCRYPTION_KEY`. Coloca `PUBLISHER_UI_PASSWORD`, `PUBLISHER_UI_SESSION_SECRET` (mínimo 32 bytes aleatorios) y `OBSERVA1_API_KEY` solo en el `.env` raíz; copia `OBSERVA1_API_KEY` a `publisher/.env`. No pongas las claves en la línea de comandos ni en el historial del shell. Completa credenciales TikTok y callback HTTPS solo en `publisher/.env`. Mantén copias cifradas y fuera del VPS de ambos `.env` y de la base de datos. La clave Fernet no se puede regenerar si hay tokens cifrados: perderla vuelve esos tokens irrecuperables. Para rotarla, primero revoca/desconecta la cuenta con la clave anterior y vuelve a autorizarla después de instalar la clave nueva. No sobrescribas la clave antes de esa migración.

La carpeta `publisher/data` debe quedar con modo `0700` y SQLite con `0600`. El contenedor corre como UID/GID 10001, así que en Linux prepara el volumen con:

```bash
sudo install -d -o 10001 -g 10001 -m 0700 /ruta/al/proyecto/publisher/data
```

Para un respaldo coherente con servicio activo, detén el contenedor y copia `publisher/data/publisher.sqlite3` junto al `.env` protegido; almacena ambas copias cifradas y fuera del host. Recupera ambos archivos juntos, conserva los permisos y vuelve a iniciar. Restaurar solo SQLite sin la misma clave Fernet no permite leer los tokens.

## Desarrollo local

1. En TikTok for Developers registra Login Kit y Content Posting API y solicita `video.upload`. El flujo no necesita `video.publish` ni `user.info.basic`. TikTok debe aprobar el producto/scope y la cuenta debe otorgar consentimiento; este código no implica esa aprobación.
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

`GET /health` no requiere autenticación. `GET /tiktok/connect`, `GET /tiktok/connection` y `POST /tiktok/disconnect` requieren el header `X-Publisher-Api-Key`. El callback `/tiktok/callback` es público para que TikTok pueda devolver el código, valida `state` de un solo uso y nunca retorna tokens. Disconnect revoca el access token con TikTok y luego borra el registro local.

## Enviar desde la interfaz del generador

La interfaz tiene un panel TikTok que usa una sesión administrativa de un solo operador. Configura `PUBLISHER_UI_PASSWORD` y `PUBLISHER_UI_SESSION_SECRET` en el `.env` de la raíz. La cookie de sesión es `HttpOnly`, `SameSite=Strict` y en `ENVIRONMENT=production` requiere HTTPS. El navegador nunca recibe `PUBLISHER_API_KEY` ni tokens OAuth.

En el panel, inicia sesión, pulsa **Conectar cuenta TikTok**, autoriza la aplicación en la ventana emergente, elige una cuenta y un video terminado, confirma el envío y sigue el estado. `DRAFT_UPLOADED` significa que TikTok lo envió al Inbox; no significa publicación. El usuario termina la publicación desde la aplicación TikTok.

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

La respuesta `202` incluye `draft_job_id`. Consulta `GET /tiktok/jobs/{draft_job_id}` con el mismo header. Los estados Publisher son `PENDING`, `VALIDATING`, `INITIALIZING`, `UPLOADING`, `PROCESSING`, `DRAFT_UPLOADED`, `PUBLISHED_BY_USER`, `REQUIRES_REAUTHORIZATION` o `FAILED`. Solo `DRAFT_UPLOADED` significa que TikTok informó `SEND_TO_USER_INBOX`; no significa que el video ya se publicó. `PUBLISH_COMPLETE` se muestra como `PUBLISHED_BY_USER`.

`description` es opcional y se conserva en el historial como texto de apoyo. La inicialización oficial de un video draft solo recibe `source_info`; el Publisher no afirma que haya enviado una descripción/caption a TikTok.

La repetición del mismo `job_id` para la misma cuenta devuelve la operación existente y no vuelve a inicializar una carga. El historial ofrece reintento solo si el worker persistió que el fallo ocurrió antes de empezar la inicialización remota. Si la inicialización pudo llegar a TikTok, el reintento queda bloqueado y se debe revisar el estado en TikTok para evitar duplicados.

El Publisher valida contenedor, códec, resolución, frecuencia, duración, tamaño y contenido con `ffprobe`. Descarga al temporal por streaming y lo elimina al terminar. TikTok documenta MP4/MOV/WebM, H.264/H.265/VP8/VP9, 23–60 FPS, lados de 360–4096 píxeles, hasta 10 minutos y 4 GB. La implementación admite MP4/MOV, que son los contenedores del generador actual.

TikTok requiere chunks de 5–64 MiB, un chunk único si el video es menor a 5 MiB, máximo 1.000 chunks y hasta 128 MiB para el último chunk. El Publisher envía los chunks en orden, espera `206` intermedio y `201` final, y no registra el `upload_url` temporal.

La ruta de detalle `GET /tiktok/jobs/{draft_job_id}` incluye `status_history`. La cola y ese historial viven en SQLite. Al reiniciar, los trabajos sin inicialización remota vuelven a la cola; si ya hay `publish_id`, el servicio consulta el estado y no vuelve a inicializar. Una operación interrumpida durante una respuesta ambigua de inicialización se marca fallida para que el propietario revise TikTok, sin reintento que pueda duplicar el borrador.

La identidad disponible en esta arquitectura es el `open_id` que devuelve TikTok. El editor no implementa cuentas ni usuarios internos; la interfaz está protegida por una contraseña administrativa de un solo operador. No se atribuye un `user_id` humano ni se presenta esta API como multiusuario.

## Despliegue en Hostinger VPS

Este runbook no cambia DNS, firewall, reverse proxy ni certificados.

1. Desde tu equipo, accede con `ssh usuario@IP_DEL_VPS`. Usa una cuenta Linux con `sudo` y autenticación SSH configurada.
2. Ubica el checkout en, por ejemplo, `/opt/generador-videos`; actualiza el repo por el mecanismo ya usado en el VPS y confirma que no haya cambios locales.
3. Instala Docker Engine y el plugin Compose siguiendo la documentación oficial de Docker para la distribución Linux del VPS. Comprueba `docker --version` y `docker compose version`.
4. Crea por separado `.env` en la raíz desde `.env.example` y `publisher/.env` desde `publisher/.env.example`. Usa el mismo `PUBLISHER_API_KEY` en ambos, y el mismo `OBSERVA1_API_KEY` en raíz y Publisher. Genera `PUBLISHER_UI_PASSWORD` y una `PUBLISHER_UI_SESSION_SECRET` aleatoria de al menos 32 bytes. Configura las credenciales TikTok y callback HTTPS solo en `publisher/.env`. Aplica `chmod 600 .env publisher/.env`. Nunca copies el secreto del Publisher al HTML o JavaScript.
5. Prepara el volumen y revisa ambas configuraciones:

   ```bash
   cd /opt/generador-videos
   sudo install -d -o 10001 -g 10001 -m 0700 publisher/data
   docker compose config
   docker compose -f publisher/docker-compose.yml config
   docker compose up -d --build
   docker compose -f publisher/docker-compose.yml up -d --build
   docker compose ps
   docker compose -f publisher/docker-compose.yml ps
   ```

6. Configura el reverse proxy HTTPS ya existente: sitio principal al upstream `127.0.0.1:8000`; callback público exacto de TikTok al upstream `127.0.0.1:8100`. No expongas directamente esos puertos por firewall. Configura los logs del proxy para omitir query parameters del callback OAuth. No se modificaron DNS, firewall, certificados ni proxy.
7. Verifica `https://TU_DOMINIO/health` para el editor y, por SSH, `curl -fsS http://127.0.0.1:8100/health` para el Publisher. Inicia sesión en el panel TikTok de la UI, completa OAuth y envía un video de prueba autorizado. La API key no debe ponerse en URL ni en frontend.
8. Revisa logs con `docker compose -f publisher/docker-compose.yml logs --tail=100` y evita activar trazas HTTP que impriman cuerpos o headers.
9. Reinicia ambos servicios con sus respectivos `docker compose restart`. Para actualizar, revisa cambios y reconstruye ambos con `up -d --build`.
10. Antes de despliegues y periódicamente, respalda la base y el `.env` cifrados fuera del VPS. Prueba recuperación en un entorno aislado.

## Pruebas y límites verificados

Las pruebas unitarias se ejecutan con `uv run --with-requirements publisher/requirements.txt --with pytest pytest -q publisher`. No publican videos reales. La aprobación de `video.upload` y una carga real requieren credenciales y cuenta autorizada; no se han afirmado como probadas.

`ENVIRONMENT` controla las validaciones del servicio, no cambia endpoints ni convierte credenciales. Para Sandbox y Production usa la Client Key/Secret que TikTok asignó a cada entorno y consérvalas separadas. Este código no detecta ni intercambia credenciales automáticamente; la disponibilidad de Content Posting API en Sandbox se debe verificar en el portal.

TikTok documenta `state` como defensa CSRF, rotación de refresh token, `video.upload` para drafts, `SEND_TO_USER_INBOX` como disponibilidad en inbox y un máximo de cinco borradores pendientes por usuario en 24 horas. Referencias vigentes: [Login Kit Web](https://developers.tiktok.com/docs/en/login-kit-web), [Upload a Video as a Draft](https://developers.tiktok.com/docs/en/content-posting-api-reference-upload-video), [Transfer Media Files](https://developers.tiktok.com/docs/en/content-posting-api-media-transfer-guide), [Send a Video File to TikTok](https://developers.tiktok.com/docs/en/content-posting-api-reference-send-video-file), [Media Requirements](https://developers.tiktok.com/docs/en/content-posting-api-media-requirements), [Get Post Status](https://developers.tiktok.com/docs/en/content-posting-api-reference-get-video-status).
