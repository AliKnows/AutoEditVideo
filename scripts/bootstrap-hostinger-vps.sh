#!/usr/bin/env bash
set -euo pipefail

if [ "$(id -u)" -ne 0 ]; then
  echo "Ejecuta este script como root o con sudo." >&2
  exit 1
fi

APP_DIR="${APP_DIR:-/opt/AutoEditVideo}"
DEPLOY_USER="${DEPLOY_USER:-${SUDO_USER:-root}}"
REPO_URL="${REPO_URL:-https://github.com/AliKnows/AutoEditVideo.git}"

if ! id "$DEPLOY_USER" >/dev/null 2>&1; then
  echo "El usuario de despliegue '$DEPLOY_USER' no existe." >&2
  exit 1
fi
DEPLOY_GROUP="$(id -gn "$DEPLOY_USER")"

info() { echo "==> $*"; }
fail() { echo "ERROR: $*" >&2; exit 1; }

if [ ! -f /etc/os-release ]; then
  fail "No se encontró /etc/os-release; usa Ubuntu 22.04/24.04 o Debian en la VPS."
fi
. /etc/os-release
case " ${ID:-} ${ID_LIKE:-} " in
  *" ubuntu "*|*" debian "*) ;;
  *) fail "Distribución '${ID:-desconocida}' no soportada. Usa Ubuntu 22.04/24.04 o Debian." ;;
esac
case "${ID:-}" in
  ubuntu|debian) DOCKER_DISTRO="$ID" ;;
  *)
    case " ${ID_LIKE:-} " in
      *" ubuntu "*) DOCKER_DISTRO="ubuntu" ;;
      *) DOCKER_DISTRO="debian" ;;
    esac
    ;;
esac

info "Instalando dependencias base"
export DEBIAN_FRONTEND=noninteractive
apt-get update
apt-get install -y ca-certificates curl gnupg git python3 rsync

info "Instalando Docker Engine y Compose plugin"
if ! command -v docker >/dev/null 2>&1 || ! docker compose version >/dev/null 2>&1; then
  install -m 0755 -d /etc/apt/keyrings
  curl -fsSL "https://download.docker.com/linux/${DOCKER_DISTRO}/gpg" -o /etc/apt/keyrings/docker.asc
  chmod a+r /etc/apt/keyrings/docker.asc
  ARCH="$(dpkg --print-architecture)"
  CODENAME="${VERSION_CODENAME:-}"
  [ -n "$CODENAME" ] || fail "No se pudo detectar VERSION_CODENAME de la distribución."
  echo "deb [arch=${ARCH} signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/${DOCKER_DISTRO} ${CODENAME} stable" \
    > /etc/apt/sources.list.d/docker.list
  apt-get update
  apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
fi
systemctl enable --now docker >/dev/null 2>&1 || true

if [ "$DEPLOY_USER" != "root" ]; then
  usermod -aG docker "$DEPLOY_USER" || true
fi

COPY_FRESH=0
if [ ! -f "$APP_DIR/docker-compose.yml" ]; then
  info "Copiando repositorio a $APP_DIR desde $REPO_URL"
  TMP_DIR="$(mktemp -d)"
  trap 'rm -rf "$TMP_DIR"' EXIT
  git clone --depth 1 "$REPO_URL" "$TMP_DIR/repo"
  rm -rf "$TMP_DIR/repo/.git"
  mkdir -p "$APP_DIR"
  cp -a "$TMP_DIR/repo/." "$APP_DIR/"
  rm -rf "$TMP_DIR"
  trap - EXIT
  COPY_FRESH=1
fi

if [ -d "$APP_DIR/.git" ]; then
  info "Aviso: $APP_DIR contiene .git. Con CI activo el código se sincroniza por rsync; no ejecutes git pull en la VPS."
fi

install -d -m 0755 "$APP_DIR"
if [ "$DEPLOY_USER" != "root" ]; then
  chown "$DEPLOY_USER:$DEPLOY_GROUP" "$APP_DIR"
  if [ "$COPY_FRESH" = "1" ]; then
    chown -R "$DEPLOY_USER:$DEPLOY_GROUP" "$APP_DIR"
  fi
fi

install -d -m 0755 "$APP_DIR/data" "$APP_DIR/music"
if [ "$DEPLOY_USER" != "root" ]; then
  chown "$DEPLOY_USER:$DEPLOY_GROUP" "$APP_DIR/data" "$APP_DIR/music"
fi
install -d -o 10001 -g 10001 -m 0700 "$APP_DIR/publisher/data"

info "Inicializando .env si faltan (sin sobrescribir archivos existentes)"
python3 "$APP_DIR/scripts/init_vps_env.py" --app-dir "$APP_DIR"
if [ "$DEPLOY_USER" != "root" ]; then
  chown "$DEPLOY_USER:$DEPLOY_GROUP" "$APP_DIR/.env" "$APP_DIR/publisher/.env" 2>/dev/null || true
fi
chmod 600 "$APP_DIR/.env" "$APP_DIR/publisher/.env" 2>/dev/null || true

if command -v ufw >/dev/null 2>&1 && ufw status 2>/dev/null | grep -q "^Status: active"; then
  info "UFW activo: permitiendo SSH, HTTP y HTTPS"
  ufw allow OpenSSH >/dev/null || true
  ufw allow 80/tcp >/dev/null || true
  ufw allow 443/tcp >/dev/null || true
  ufw allow 443/udp >/dev/null || true
fi

cat <<EOF

VPS preparada en $APP_DIR.

Siguientes pasos:
1. Edita $APP_DIR/.env
   - Define DOMAIN=tu-dominio.com
   - Si los puertos 80/443 están libres, pon ENABLE_CADDY_PROXY=true
   - Revisa PUBLISHER_UI_PASSWORD (por defecto 123456)
2. Edita $APP_DIR/publisher/.env
   - TIKTOK_CLIENT_KEY, TIKTOK_CLIENT_SECRET
   - TIKTOK_REDIRECT_URI=https://tu-dominio.com/tiktok/callback
   - TIKTOK_OAUTH_SCOPES=video.upload (agrega video.publish solo si TikTok lo aprueba)
3. Asegura que los puertos 22, 80 y 443 estén abiertos en el firewall de Hostinger.
4. Despliega con GitHub Actions (secrets VPS_HOST, VPS_USER, VPS_SSH_KEY, VPS_KNOWN_HOSTS)
   o desde tu equipo con scripts/deploy-from-local.sh.

Usuario de despliegue SSH: $DEPLOY_USER (si no es root, debe tener sudo sin contraseña).
EOF
