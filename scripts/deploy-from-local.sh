#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

: "${VPS_HOST:?Define VPS_HOST con la IP o hostname de la VPS}"
VPS_USER="${VPS_USER:-root}"
SSH_KEY="${SSH_KEY:-$HOME/.ssh/id_ed25519}"
SSH_PORT="${SSH_PORT:-22}"
APP_DIR="${APP_DIR:-/opt/AutoEditVideo}"

if [ ! -f "$SSH_KEY" ]; then
  echo "No existe la clave SSH: $SSH_KEY" >&2
  exit 1
fi
if [ ! -f scripts/rsync-excludes.txt ]; then
  echo "Falta scripts/rsync-excludes.txt" >&2
  exit 1
fi

SSH_OPTS=(-i "$SSH_KEY" -p "$SSH_PORT" -o StrictHostKeyChecking=accept-new)
RSYNC_SSH="ssh -i $(printf '%q' "$SSH_KEY") -p $(printf '%q' "$SSH_PORT") -o StrictHostKeyChecking=accept-new"

echo "==> Verificando VPS preparada ($VPS_USER@$VPS_HOST:$APP_DIR)"
ssh "${SSH_OPTS[@]}" "$VPS_USER@$VPS_HOST" \
  "test -d '$APP_DIR' && test -f '$APP_DIR/.env' && test -f '$APP_DIR/publisher/.env' && command -v docker >/dev/null && docker compose version >/dev/null && command -v rsync >/dev/null && command -v python3 >/dev/null" \
  || {
    echo "La VPS aún no está preparada. Ejecuta primero scripts/bootstrap-hostinger-vps.sh en la VPS y completa los .env." >&2
    exit 1
  }

echo "==> Sincronizando código (sin .env, datos ni música local)"
rsync -avz -e "$RSYNC_SSH" \
  --exclude-from=scripts/rsync-excludes.txt \
  . "$VPS_USER@$VPS_HOST:$APP_DIR/"

echo "==> Desplegando en la VPS"
ssh "${SSH_OPTS[@]}" "$VPS_USER@$VPS_HOST" "cd '$APP_DIR' && bash scripts/deploy-remote.sh"
