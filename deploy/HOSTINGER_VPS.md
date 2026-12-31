# Desplegar en Hostinger VPS (IaaS)

Guía para instalar la aplicación completa (generador + Publisher TikTok + proxy HTTPS opcional) en una VPS de Hostinger con Ubuntu 22.04/24.04 o Debian.

## 1. Requisitos

- VPS Hostinger IaaS con Ubuntu 22.04/24.04 o Debian (recomendado 2+ vCPU, 4 GB RAM, 20+ GB de disco).
- Acceso SSH como `root` o usuario con `sudo`.
- Puertos `22`, `80` y `443` abiertos en el firewall de Hostinger/hPanel y en el sistema.
- Un dominio (o subdominio) apuntando a la IP de la VPS para usar HTTPS y OAuth de TikTok.
- Credenciales de una app de TikTok for Developers con Login Kit y Content Posting API.

> Los videos, SQLite y los `.env` viven en la VPS. El despliegue automático **no sincroniza** `.env`, `data/`, `publisher/data/` ni `music/`.

## 2. Preparar la VPS (una sola vez)

Conéctate por SSH:

```bash
ssh root@IP_DE_TU_VPS
```

Con el código ya subido a `main` en GitHub, ejecuta el bootstrap:

```bash
curl -fsSL https://raw.githubusercontent.com/AliKnows/AutoEditVideo/main/scripts/bootstrap-hostinger-vps.sh \
  -o /tmp/bootstrap-hostinger-vps.sh
sudo REPO_URL=https://github.com/AliKnows/AutoEditVideo.git bash /tmp/bootstrap-hostinger-vps.sh
```

> No hace falta hacer `git clone` manualmente en la VPS: el bootstrap copia el código en `/opt/AutoEditVideo` (sin `.git`). Si prefieres clonar antes, usa exactamente `/opt/AutoEditVideo` y luego ejecuta el bootstrap dentro del repo; no uses `git pull` en la VPS si vas a desplegar con GitHub Actions, porque el CI actualiza por `rsync` y `.git` quedaría desincronizado.

El script:

- instala Docker Engine, Compose plugin, git, rsync, curl y python3;
- copia el repositorio en `/opt/AutoEditVideo` si aún no está;
- crea `data/`, `music/` y `publisher/data/` (con dueño `10001:10001` y modo `0700`);
- genera `.env` y `publisher/.env` con claves aleatorias sincronizadas y `TOKEN_ENCRYPTION_KEY` Fernet;
- si UFW está activo, permite SSH, 80 y 443.

No sobrescribe `.env` ni datos existentes si vuelves a ejecutarlo.

## 3. Configurar los `.env` en la VPS

### `/opt/AutoEditVideo/.env`

Edita con `nano /opt/AutoEditVideo/.env` y revisa:

```env
ENVIRONMENT=production
WEB_BIND_HOST=127.0.0.1
DOMAIN=tu-dominio.com
ENABLE_CADDY_PROXY=true
PUBLISHER_UI_PASSWORD=123456
```

- `DOMAIN`: solo el hostname, sin `https://` ni `/`.
- `ENABLE_CADDY_PROXY=true`: levanta Caddy en 80/443 con HTTPS automático (Let's Encrypt). Debe ser `false` si ya tienes Nginx/Apache usando esos puertos.
- Si todavía no tienes dominio, deja `DOMAIN=` vacío, `ENABLE_CADDY_PROXY=false` y usa un túnel SSH (`ssh -L 8000:127.0.0.1:8000 root@IP_VPS`) para probar en `http://localhost:8000`. Para conectar TikTok necesitarás HTTPS con dominio real.

### `/opt/AutoEditVideo/publisher/.env`

Edita con `nano /opt/AutoEditVideo/publisher/.env` y completa:

```env
ENVIRONMENT=production
DEBUG=false
TIKTOK_CLIENT_KEY=...
TIKTOK_CLIENT_SECRET=...
TIKTOK_REDIRECT_URI=https://tu-dominio.com/tiktok/callback
TIKTOK_OAUTH_SCOPES=video.upload
PUBLISHER_DATABASE=/data/publisher.sqlite3
EDITOR_BASE_URL=http://web:8000
```

- Usa `TIKTOK_OAUTH_SCOPES=video.upload` mientras TikTok no haya aprobado publicación directa. Cuando apruebe `video.publish`, cambia a `video.upload,video.publish` y reautoriza la cuenta.
- No cambies `PUBLISHER_API_KEY` ni `OBSERVA1_API_KEY` solo en un archivo: deben coincidir en ambos `.env`.
- `TOKEN_ENCRYPTION_KEY` ya fue generada por el bootstrap. Consérvala: sin ella no se pueden descifrar los tokens OAuth guardados.

Protege los archivos:

```bash
chmod 600 /opt/AutoEditVideo/.env /opt/AutoEditVideo/publisher/.env
```

## 4. DNS y firewall en Hostinger

1. En hPanel, agrega un registro DNS `A` para tu dominio o subdominio apuntando a la IP de la VPS.
2. En el firewall de Hostinger permite `22/tcp`, `80/tcp`, `443/tcp` y `443/udp`.
3. Si usas el proxy Caddy incluido, no debe haber otro servicio ocupando 80/443 en la VPS.

## 5. Configurar GitHub Actions

En GitHub → Settings → Secrets and variables → Actions crea:

| Secreto | Valor |
| --- | --- |
| `VPS_HOST` | IP o hostname de la VPS |
| `VPS_USER` | `root` (o el usuario de despliegue con `sudo`) |
| `VPS_SSH_KEY` | Contenido de la clave privada SSH de despliegue |
| `VPS_KNOWN_HOSTS` | Salida de `ssh-keyscan -H IP_VPS` |

Crear clave de despliegue (sin passphrase, porque Actions no la desbloquea):

```bash
ssh-keygen -t ed25519 -C "github-actions-autoeditvideo" -f ~/.ssh/autoeditvideo_deploy -N ""
cat ~/.ssh/autoeditvideo_deploy.pub
ssh-keyscan -H IP_VPS
```

Agrega la clave pública a `/root/.ssh/authorized_keys` en la VPS (o desde hPanel → SSH Keys) y pega la clave privada y `known_hosts` en los secretos de GitHub.

## 6. Desplegar

Opción A: automático con GitHub Actions. Haz commit y push a `main`; el workflow **CI Tests** ejecuta pruebas y luego **Deploy to VPS** valida los `.env`, sincroniza el código, construye imágenes, levanta servicios y comprueba la salud. También puedes lanzar **Deploy to VPS** manualmente con `workflow_dispatch`.

Opción B: manual desde tu equipo:

```bash
VPS_HOST=IP_VPS \
VPS_USER=root \
SSH_KEY=~/.ssh/autoeditvideo_deploy \
./scripts/deploy-from-local.sh
```

El script remoto ejecuta `scripts/validate_vps_env.py`, `docker compose config`, `docker compose up -d --build` para generador y Publisher, levanta el proxy Caddy si `ENABLE_CADDY_PROXY=true` y verifica `/health/ready` y `/health`.

## 7. Verificar en la VPS

```bash
cd /opt/AutoEditVideo
docker compose ps
docker compose -f publisher/docker-compose.yml ps
docker compose -f docker-compose.proxy.yml ps

curl -fsS http://127.0.0.1:8000/health/ready
curl -fsS http://127.0.0.1:8100/health
curl -fsS https://tu-dominio.com/health/ready
```

Después:

1. Abre `https://tu-dominio.com`.
2. Entra en **Acceso de operador** con la contraseña `123456` (o la que hayas puesto en `.env`).
3. Pulsa **Conectar o reautorizar TikTok**.
4. En TikTok for Developers, el callback registrado debe ser exactamente `https://tu-dominio.com/tiktok/callback`.
5. Genera o selecciona un video y envíalo como borrador para comprobar `DRAFT_UPLOADED`.

## 8. Operación diaria

```bash
cd /opt/AutoEditVideo

# Logs
docker compose logs --tail=100 web
docker compose -f publisher/docker-compose.yml logs --tail=100 publisher
docker compose -f docker-compose.proxy.yml logs --tail=100

# Reiniciar
docker compose restart
docker compose -f publisher/docker-compose.yml restart
docker compose -f docker-compose.proxy.yml restart

# Actualizar manualmente
docker compose up -d --build
docker compose -f publisher/docker-compose.yml up -d --build
```

Respalda de forma cifrada y fuera de la VPS: `.env`, `publisher/.env`, `data/` y `publisher/data/publisher.sqlite3`. Para una copia coherente de SQLite, detén Publisher antes de copiar `publisher.sqlite3` y vuelve a iniciarlo.

## 9. Si ya tienes Nginx o Apache en 80/443

Deja `ENABLE_CADDY_PROXY=false`. Configura tu proxy existente con:

- `/` → `http://127.0.0.1:8000`
- `/tiktok/callback` → `http://127.0.0.1:8100`
- `client_max_body_size` amplio (por ejemplo `2048m`) y timeouts de subida/render largos.
- Logs del proxy sin query string del callback OAuth (`$uri` en lugar de `$request`).

Ejemplo mínimo Nginx:

```nginx
server {
    listen 443 ssl http2;
    server_name tu-dominio.com;
    # ssl_certificate / ssl_certificate_key ...

    client_max_body_size 2048m;

    location = /tiktok/callback {
        proxy_pass http://127.0.0.1:8100;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-Proto $scheme;
    }

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection "upgrade";
        proxy_read_timeout 300s;
        proxy_send_timeout 300s;
        proxy_request_buffering off;
    }
}
```

## Problemas frecuentes

- **`ERROR de configuración VPS`**: revisa el mensaje; normalmente falta `TIKTOK_REDIRECT_URI`, no coincide `PUBLISHER_API_KEY` o queda `ENABLE_CADDY_PROXY=true` sin `DOMAIN`.
- **Caddy no obtiene certificado**: comprueba DNS apuntando a la VPS y puertos 80/443 abiertos.
- **`publisher` no arranca**: `publisher/.env` debe tener `ENVIRONMENT=production`, `DEBUG=false`, callback HTTPS y credenciales TikTok reales.
- **Permiso en `publisher/data`**: ejecuta `sudo install -d -o 10001 -g 10001 -m 0700 /opt/AutoEditVideo/publisher/data`.
- **Puerto 80/443 ocupado**: desactiva `ENABLE_CADDY_PROXY` y usa tu proxy actual.
