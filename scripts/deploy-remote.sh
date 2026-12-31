#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_DIR="${APP_DIR:-$(cd "$SCRIPT_DIR/.." && pwd)}"
cd "$APP_DIR"

if [ ! -f .env ]; then
  echo "Falta $APP_DIR/.env. Ejecuta scripts/bootstrap-hostinger-vps.sh o crea el archivo desde .env.example." >&2
  exit 1
fi
if [ ! -f publisher/.env ]; then
  echo "Falta $APP_DIR/publisher/.env. Créalo desde publisher/.env.example." >&2
  exit 1
fi

for cmd in docker python3 curl; do
  if ! command -v "$cmd" >/dev/null 2>&1; then
    echo "Falta el comando '$cmd' en la VPS. Ejecuta scripts/bootstrap-hostinger-vps.sh." >&2
    exit 1
  fi
done
if ! docker compose version >/dev/null 2>&1; then
  echo "Falta Docker Compose v2 (docker compose). Ejecuta scripts/bootstrap-hostinger-vps.sh." >&2
  exit 1
fi

python3 scripts/validate_vps_env.py .env publisher/.env

mkdir -p data music
if [ "$(id -u)" = "0" ]; then
  install -d -o 10001 -g 10001 -m 0700 publisher/data
elif [ "$(stat -c '%u:%g' publisher/data 2>/dev/null || true)" = "10001:10001" ]; then
  :
elif command -v sudo >/dev/null 2>&1 && sudo -n true 2>/dev/null; then
  sudo -n install -d -o 10001 -g 10001 -m 0700 publisher/data
else
  echo "Se necesita root o sudo sin contraseña para preparar publisher/data con UID/GID 10001." >&2
  exit 1
fi

docker compose config >/dev/null
docker compose -f publisher/docker-compose.yml config >/dev/null

IFS='|' read -r DOMAIN PROXY_ENABLED < <(python3 - "$APP_DIR" <<'PY'
import sys
from pathlib import Path

root = Path(sys.argv[1]) / ".env"
values = {}
for raw in root.read_text(encoding="utf-8").splitlines():
    line = raw.strip()
    if not line or line.startswith("#") or "=" not in line:
        continue
    key, value = line.split("=", 1)
    values[key.strip()] = value.strip().strip('"').strip("'")
print(f"{values.get('DOMAIN', '').strip()}|{str(values.get('ENABLE_CADDY_PROXY', 'false')).strip().lower()}")
PY
)

if [ "$PROXY_ENABLED" = "true" ] || [ "$PROXY_ENABLED" = "1" ] || [ "$PROXY_ENABLED" = "yes" ] || [ "$PROXY_ENABLED" = "on" ]; then
  if [ -z "$DOMAIN" ]; then
    echo "ENABLE_CADDY_PROXY está activo pero falta DOMAIN en .env." >&2
    exit 1
  fi
  DOMAIN="$DOMAIN" docker compose -f docker-compose.proxy.yml config >/dev/null
fi

# Generador (crea la red observa1_internal)
docker compose up -d --build
# Publisher (se une a la red externa y espera al generador)
docker compose -f publisher/docker-compose.yml up -d --build

wait_healthy() {
  local name="$1"
  local url="$2"
  local i code
  for i in $(seq 1 45); do
    code="$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 "$url" || echo 000)"
    if [ "$code" = "200" ]; then
      echo "$name saludable."
      return 0
    fi
    echo "Esperando $name... ($i/45)"
    sleep 2
  done
  echo "$name NO respondió en $url." >&2
  return 1
}

wait_healthy "Generador" "http://127.0.0.1:8000/health/ready" || {
  docker compose logs --tail=80 web || true
  exit 1
}
wait_healthy "Publisher" "http://127.0.0.1:8100/health" || {
  docker compose -f publisher/docker-compose.yml logs --tail=80 publisher || true
  exit 1
}

if [ "$PROXY_ENABLED" = "true" ] || [ "$PROXY_ENABLED" = "1" ] || [ "$PROXY_ENABLED" = "yes" ] || [ "$PROXY_ENABLED" = "on" ]; then
  docker compose -f docker-compose.proxy.yml up -d
  docker compose -f docker-compose.proxy.yml ps
  echo "Proxy HTTPS iniciado para https://$DOMAIN (los certificados pueden tardar unos segundos)."
else
  echo "Proxy Caddy desactivado; servicios accesibles solo en 127.0.0.1:8000 y 127.0.0.1:8100."
fi

echo "Despliegue exitoso en VPS ($APP_DIR)."
docker compose ps
docker compose -f publisher/docker-compose.yml ps
