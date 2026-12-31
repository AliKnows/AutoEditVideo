from __future__ import annotations

import base64
import shutil
import subprocess
import sys
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
VALIDATOR = ROOT / "scripts" / "validate_vps_env.py"
INIT_ENV = ROOT / "scripts" / "init_vps_env.py"


def _write_env(path: Path, values: dict[str, str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "\n".join(f"{key}={value}" for key, value in values.items()) + "\n",
        encoding="utf-8",
    )


def _load_env(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def _valid_root(**overrides: str) -> dict[str, str]:
    values = {
        "ENVIRONMENT": "production",
        "OBSERVA1_API_KEY": "observa-key-1234567890",
        "PUBLISHER_API_KEY": "a" * 48,
        "PUBLISHER_BASE_URL": "http://publisher:8100",
        "PUBLISHER_UI_PASSWORD": "123456",
        "PUBLISHER_UI_SESSION_SECRET": "b" * 48,
        "WEB_BIND_HOST": "127.0.0.1",
        "DOMAIN": "videos.example.com",
        "ENABLE_CADDY_PROXY": "true",
    }
    values.update(overrides)
    return values


def _valid_publisher(**overrides: str) -> dict[str, str]:
    values = {
        "ENVIRONMENT": "production",
        "DEBUG": "false",
        "TIKTOK_CLIENT_KEY": "client-key",
        "TIKTOK_CLIENT_SECRET": "client-secret",
        "TIKTOK_REDIRECT_URI": "https://videos.example.com/tiktok/callback",
        "TIKTOK_OAUTH_SCOPES": "video.upload",
        "PUBLISHER_API_KEY": "a" * 48,
        "TOKEN_ENCRYPTION_KEY": base64.urlsafe_b64encode(b"k" * 32).decode(),
        "PUBLISHER_DATABASE": "/data/publisher.sqlite3",
        "EDITOR_BASE_URL": "http://web:8000",
        "OBSERVA1_API_KEY": "observa-key-1234567890",
    }
    values.update(overrides)
    return values


def _run_validator(tmp_path: Path, root: dict[str, str], publisher: dict[str, str]):
    _write_env(tmp_path / ".env", root)
    _write_env(tmp_path / "publisher" / ".env", publisher)
    return subprocess.run(
        [sys.executable, str(VALIDATOR), ".env", "publisher/.env"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )


def test_validate_vps_env_accepts_valid_production_config(tmp_path):
    result = _run_validator(tmp_path, _valid_root(), _valid_publisher())
    assert result.returncode == 0, result.stderr
    assert "Configuración VPS validada." in result.stdout


@pytest.mark.parametrize(
    ("root_override", "publisher_override", "expected"),
    [
        ({"PUBLISHER_API_KEY": "c" * 48}, {}, "PUBLISHER_API_KEY debe coincidir"),
        ({"ENVIRONMENT": "development"}, {}, ".env debe tener ENVIRONMENT=production"),
        ({}, {"TIKTOK_REDIRECT_URI": "http://videos.example.com/tiktok/callback"}, "https://<dominio>/tiktok/callback"),
        ({}, {"TIKTOK_OAUTH_SCOPES": "video.publish"}, "debe incluir video.upload"),
        ({}, {"DEBUG": "true"}, "DEBUG=false"),
        ({}, {"TOKEN_ENCRYPTION_KEY": "no-es-fernet"}, "clave Fernet válida"),
        ({"DOMAIN": "other.example.com"}, {}, "mismo dominio que DOMAIN"),
        ({"ENABLE_CADDY_PROXY": "true", "DOMAIN": ""}, {}, "requiere DOMAIN"),
    ],
)
def test_validate_vps_env_rejects_bad_production_config(
    tmp_path, root_override, publisher_override, expected
):
    root = _valid_root(**root_override)
    publisher = _valid_publisher(**publisher_override)
    result = _run_validator(tmp_path, root, publisher)
    assert result.returncode == 1
    assert expected in result.stderr


def test_init_vps_env_creates_synced_secrets_and_preserves_existing(tmp_path):
    shutil.copy(ROOT / ".env.example", tmp_path / ".env.example")
    (tmp_path / "publisher").mkdir()
    shutil.copy(ROOT / "publisher" / ".env.example", tmp_path / "publisher" / ".env.example")

    first = subprocess.run(
        [sys.executable, str(INIT_ENV), "--app-dir", str(tmp_path)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert first.returncode == 0, first.stderr
    root_env = tmp_path / ".env"
    publisher_env = tmp_path / "publisher" / ".env"
    assert root_env.is_file() and publisher_env.is_file()
    assert (root_env.stat().st_mode & 0o777) == 0o600
    assert (publisher_env.stat().st_mode & 0o777) == 0o600

    root = _load_env(root_env)
    publisher = _load_env(publisher_env)
    assert root["ENVIRONMENT"] == "production"
    assert publisher["ENVIRONMENT"] == "production"
    assert root["PUBLISHER_UI_PASSWORD"] == "123456"
    assert root["PUBLISHER_API_KEY"] == publisher["PUBLISHER_API_KEY"]
    assert len(root["PUBLISHER_API_KEY"]) >= 32
    assert root["OBSERVA1_API_KEY"] == publisher["OBSERVA1_API_KEY"]
    assert len(root["PUBLISHER_UI_SESSION_SECRET"]) >= 32
    assert len(base64.urlsafe_b64decode(publisher["TOKEN_ENCRYPTION_KEY"])) == 32
    assert publisher["TIKTOK_REDIRECT_URI"] == ""
    assert publisher["PUBLISHER_API_KEY"] not in first.stdout
    assert publisher["TOKEN_ENCRYPTION_KEY"] not in first.stdout

    root_env.write_text("# marca-local\n" + root_env.read_text(encoding="utf-8"), encoding="utf-8")
    before = publisher_env.read_text(encoding="utf-8")
    second = subprocess.run(
        [sys.executable, str(INIT_ENV), "--app-dir", str(tmp_path)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert second.returncode == 0, second.stderr
    assert "# marca-local" in root_env.read_text(encoding="utf-8")
    assert publisher_env.read_text(encoding="utf-8") == before
    assert "ya existía" in second.stdout


def test_vps_scripts_and_proxy_are_packaged():
    for relative in (
        "scripts/bootstrap-hostinger-vps.sh",
        "scripts/deploy-remote.sh",
        "scripts/deploy-from-local.sh",
        "scripts/rsync-excludes.txt",
        "docker-compose.proxy.yml",
        "deploy/Caddyfile",
    ):
        assert (ROOT / relative).is_file(), relative
