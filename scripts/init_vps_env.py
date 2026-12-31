#!/usr/bin/env python3
"""Inicializa `.env` y `publisher/.env` en la VPS con secretos aleatorios.

- No sobrescribe archivos existentes.
- Mantiene sincronizadas PUBLISHER_API_KEY y OBSERVA1_API_KEY.
- No imprime valores secretos.
"""

from __future__ import annotations

import argparse
import base64
import os
import secrets
from pathlib import Path


def generate_token(nbytes: int = 48) -> str:
    return secrets.token_urlsafe(nbytes)


def generate_api_key() -> str:
    return secrets.token_hex(24)


def generate_fernet_key() -> str:
    return base64.urlsafe_b64encode(os.urandom(32)).decode("ascii")


def parse_env(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.is_file():
        return values
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def render_template(template: str, updates: dict[str, str]) -> str:
    out: list[str] = []
    seen: set[str] = set()
    for line in template.splitlines():
        stripped = line.strip()
        if stripped and not stripped.startswith("#") and "=" in stripped:
            key = stripped.split("=", 1)[0].strip()
            if key in updates:
                out.append(f"{key}={updates[key]}")
                seen.add(key)
                continue
        out.append(line)
    for key, value in updates.items():
        if key not in seen:
            out.append(f"{key}={value}")
    return "\n".join(out) + "\n"


def initialize(app_dir: Path) -> list[str]:
    root_env = app_dir / ".env"
    pub_env = app_dir / "publisher" / ".env"
    root_example = app_dir / ".env.example"
    pub_example = app_dir / "publisher" / ".env.example"
    messages: list[str] = []

    root_values = parse_env(root_env)
    pub_values = parse_env(pub_env)

    publisher_api_key = (
        root_values.get("PUBLISHER_API_KEY")
        or pub_values.get("PUBLISHER_API_KEY")
        or generate_api_key()
    )
    observa_key = (
        root_values.get("OBSERVA1_API_KEY")
        or pub_values.get("OBSERVA1_API_KEY")
        or generate_api_key()
    )
    session_secret = root_values.get("PUBLISHER_UI_SESSION_SECRET") or generate_token(48)
    fernet_key = pub_values.get("TOKEN_ENCRYPTION_KEY") or generate_fernet_key()

    created: list[Path] = []
    if not root_env.exists():
        if not root_example.is_file():
            raise FileNotFoundError(f"Falta {root_example}")
        content = render_template(
            root_example.read_text(encoding="utf-8"),
            {
                "PUBLISHER_API_KEY": publisher_api_key,
                "PUBLISHER_UI_SESSION_SECRET": session_secret,
                "OBSERVA1_API_KEY": observa_key,
            },
        )
        root_env.parent.mkdir(parents=True, exist_ok=True)
        root_env.write_text(content, encoding="utf-8")
        os.chmod(root_env, 0o600)
        created.append(root_env)
        messages.append("Creado .env con secretos aleatorios.")
    else:
        messages.append(".env ya existía; no se modificó.")

    if not pub_env.exists():
        if not pub_example.is_file():
            raise FileNotFoundError(f"Falta {pub_example}")
        content = render_template(
            pub_example.read_text(encoding="utf-8"),
            {
                "PUBLISHER_API_KEY": publisher_api_key,
                "OBSERVA1_API_KEY": observa_key,
                "TOKEN_ENCRYPTION_KEY": fernet_key,
            },
        )
        pub_env.parent.mkdir(parents=True, exist_ok=True)
        pub_env.write_text(content, encoding="utf-8")
        os.chmod(pub_env, 0o600)
        created.append(pub_env)
        messages.append("Creado publisher/.env con secreto Fernet y claves sincronizadas.")
    else:
        messages.append("publisher/.env ya existía; no se modificó.")

    pending: list[str] = []
    final_root = parse_env(root_env)
    final_pub = parse_env(pub_env)
    for key in ("TIKTOK_CLIENT_KEY", "TIKTOK_CLIENT_SECRET", "TIKTOK_REDIRECT_URI"):
        if not final_pub.get(key):
            pending.append(f"publisher/.env:{key}")
    if pending:
        messages.append("Pendiente de completar: " + ", ".join(pending))
    return messages


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app-dir", type=Path, default=Path.cwd())
    args = parser.parse_args()
    for message in initialize(args.app_dir.resolve()):
        print(message)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
