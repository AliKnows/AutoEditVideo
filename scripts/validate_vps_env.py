#!/usr/bin/env python3
"""Valida los `.env` de producción antes de desplegar en la VPS.

No imprime valores de secretos: solo nombres de variables y mensajes de error.
"""

from __future__ import annotations

import base64
import binascii
import re
import sys
from pathlib import Path
from urllib.parse import urlsplit


SUPPORTED_SCOPES = {"video.upload", "video.publish"}
LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}
HOSTNAME_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?$")


def load_env(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def _is_valid_fernet_key(value: str) -> bool:
    try:
        decoded = base64.urlsafe_b64decode(value.encode("ascii"))
    except (ValueError, binascii.Error, UnicodeEncodeError):
        return False
    return len(decoded) == 32


def _is_truthy(value: str | None) -> bool:
    return str(value or "").strip().lower() in {"1", "true", "yes", "on"}


def validate_env_files(root_path: Path, publisher_path: Path) -> tuple[list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []

    if not root_path.is_file():
        return [f"falta {root_path}"], warnings
    if not publisher_path.is_file():
        return [f"falta {publisher_path}"], warnings

    root = load_env(root_path)
    publisher = load_env(publisher_path)

    for key in (
        "PUBLISHER_API_KEY",
        "PUBLISHER_BASE_URL",
        "PUBLISHER_UI_PASSWORD",
        "PUBLISHER_UI_SESSION_SECRET",
    ):
        if not root.get(key):
            errors.append(f"falta {key} en .env")
    for key in (
        "TIKTOK_CLIENT_KEY",
        "TIKTOK_CLIENT_SECRET",
        "TIKTOK_REDIRECT_URI",
        "PUBLISHER_API_KEY",
        "TOKEN_ENCRYPTION_KEY",
        "EDITOR_BASE_URL",
    ):
        if not publisher.get(key):
            errors.append(f"falta {key} en publisher/.env")

    if root.get("ENVIRONMENT") != "production":
        errors.append(".env debe tener ENVIRONMENT=production")
    if publisher.get("ENVIRONMENT") != "production":
        errors.append("publisher/.env debe tener ENVIRONMENT=production")
    if publisher.get("DEBUG", "false").lower() not in {"0", "false", "no", "off"}:
        errors.append("publisher/.env debe tener DEBUG=false en producción")

    if len(root.get("PUBLISHER_UI_PASSWORD", "")) < 6:
        errors.append("PUBLISHER_UI_PASSWORD debe tener al menos 6 caracteres")
    if len(root.get("PUBLISHER_UI_SESSION_SECRET", "")) < 32:
        errors.append("PUBLISHER_UI_SESSION_SECRET debe tener al menos 32 caracteres")
    if len(root.get("PUBLISHER_API_KEY", "")) < 32:
        errors.append("PUBLISHER_API_KEY debe tener al menos 32 caracteres")

    if root.get("PUBLISHER_API_KEY") != publisher.get("PUBLISHER_API_KEY"):
        errors.append("PUBLISHER_API_KEY debe coincidir en .env y publisher/.env")
    if root.get("OBSERVA1_API_KEY", "") != publisher.get("OBSERVA1_API_KEY", ""):
        errors.append("OBSERVA1_API_KEY debe coincidir en .env y publisher/.env")
    if root.get("PUBLISHER_BASE_URL") != "http://publisher:8100":
        errors.append("PUBLISHER_BASE_URL debe ser http://publisher:8100 en la red Compose")
    if publisher.get("EDITOR_BASE_URL") != "http://web:8000":
        errors.append("EDITOR_BASE_URL debe ser http://web:8000 en la red Compose")
    if publisher.get("PUBLISHER_DATABASE", "/data/publisher.sqlite3") != "/data/publisher.sqlite3":
        errors.append("PUBLISHER_DATABASE debe ser /data/publisher.sqlite3")

    token_key = publisher.get("TOKEN_ENCRYPTION_KEY", "")
    if token_key and not _is_valid_fernet_key(token_key):
        errors.append("TOKEN_ENCRYPTION_KEY debe ser una clave Fernet válida")

    redirect = publisher.get("TIKTOK_REDIRECT_URI", "")
    if redirect:
        parsed = urlsplit(redirect)
        if (
            parsed.scheme != "https"
            or not parsed.hostname
            or parsed.username
            or parsed.password
            or parsed.query
            or parsed.fragment
            or parsed.path != "/tiktok/callback"
        ):
            errors.append("TIKTOK_REDIRECT_URI debe ser https://<dominio>/tiktok/callback")
        elif "TU_DOMINIO" in redirect or "tu-dominio" in redirect.lower():
            errors.append("TIKTOK_REDIRECT_URI aún contiene un dominio de ejemplo")

        domain = root.get("DOMAIN", "").strip().lower()
        if domain:
            if not HOSTNAME_RE.fullmatch(domain) or ".." in domain:
                errors.append("DOMAIN debe ser un hostname sin https:// ni rutas")
            elif parsed.hostname and parsed.hostname.lower() != domain:
                errors.append("TIKTOK_REDIRECT_URI debe usar el mismo dominio que DOMAIN")

    scopes = {
        item.strip()
        for item in publisher.get("TIKTOK_OAUTH_SCOPES", "video.upload,video.publish").split(",")
        if item.strip()
    }
    if "video.upload" not in scopes or not scopes <= SUPPORTED_SCOPES:
        errors.append(
            "TIKTOK_OAUTH_SCOPES debe incluir video.upload y solo scopes soportados"
        )

    proxy_enabled = _is_truthy(root.get("ENABLE_CADDY_PROXY"))
    domain = root.get("DOMAIN", "").strip()
    if proxy_enabled and not domain:
        errors.append("ENABLE_CADDY_PROXY=true requiere DOMAIN en .env")
    if root.get("WEB_BIND_HOST", "127.0.0.1") not in LOOPBACK_HOSTS:
        warnings.append("WEB_BIND_HOST no es loopback; expone el puerto 8000.")
    if not proxy_enabled:
        warnings.append(
            "Proxy Caddy desactivado: la app queda solo en 127.0.0.1 (usa túnel SSH o "
            "activa DOMAIN/ENABLE_CADDY_PROXY)."
        )

    return errors, warnings


def main(argv: list[str]) -> int:
    root_path = Path(argv[1]) if len(argv) > 1 else Path(".env")
    publisher_path = Path(argv[2]) if len(argv) > 2 else Path("publisher/.env")
    errors, warnings = validate_env_files(root_path, publisher_path)
    for warning in warnings:
        print("AVISO: " + warning)
    if errors:
        for error in errors:
            print("ERROR de configuración VPS: " + error, file=sys.stderr)
        return 1
    print("Configuración VPS validada.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
