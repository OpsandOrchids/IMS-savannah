"""Environment-based configuration (app-operability: Environment-based configuration).

Settings are evaluated in a fresh interpreter so each case gets a clean environment
and the already-configured settings of the test process are untouched.
"""

import os
import subprocess
import sys
from pathlib import Path

from django.conf import settings

APP_DIR = Path(__file__).resolve().parent.parent

PRODUCTION_ENV = {
    "DJANGO_DEBUG": "false",
    "DJANGO_SECRET_KEY": "test-secret-key",
    "DJANGO_ALLOWED_HOSTS": "203.0.113.10",
    "POSTGRES_HOST": "db",
    "POSTGRES_DB": "ims",
    "POSTGRES_USER": "ims",
    "POSTGRES_PASSWORD": "secret",
}


def load_settings(overrides: dict[str, str], expression: str = "settings.SECRET_KEY"):
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith(("DJANGO_", "POSTGRES_"))
    }
    env.update(
        {
            "DJANGO_SETTINGS_MODULE": "ims.settings",
            # Never pick up a developer's app/.env in these tests.
            "DJANGO_ENV_FILE": str(APP_DIR / "nonexistent-test.env"),
            "PYTHONPATH": str(APP_DIR),
        }
    )
    env.update(overrides)
    code = f"from django.conf import settings; print({expression})"
    return subprocess.run(
        [sys.executable, "-c", code],
        cwd=APP_DIR,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )


def test_missing_secret_key_fails_startup_when_not_debug():
    env = {k: v for k, v in PRODUCTION_ENV.items() if k != "DJANGO_SECRET_KEY"}
    result = load_settings(env)
    assert result.returncode != 0
    assert "DJANGO_SECRET_KEY" in result.stderr


def test_missing_database_setting_fails_startup_when_not_debug():
    env = {k: v for k, v in PRODUCTION_ENV.items() if k != "POSTGRES_PASSWORD"}
    result = load_settings(env)
    assert result.returncode != 0
    assert "POSTGRES_PASSWORD" in result.stderr


def test_debug_defaults_to_false():
    env = {k: v for k, v in PRODUCTION_ENV.items() if k != "DJANGO_DEBUG"}
    result = load_settings(env, "settings.DEBUG")
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "False"


def test_complete_production_environment_loads():
    result = load_settings(PRODUCTION_ENV, "settings.ALLOWED_HOSTS")
    assert result.returncode == 0, result.stderr
    assert "203.0.113.10" in result.stdout


def test_plain_http_deployment_settings():
    env = {
        **PRODUCTION_ENV,
        "DJANGO_SECURE_COOKIES": "false",
        "DJANGO_CSRF_TRUSTED_ORIGINS": "http://203.0.113.10",
    }
    result = load_settings(
        env,
        "settings.SESSION_COOKIE_SECURE, settings.CSRF_COOKIE_SECURE, "
        "settings.CSRF_TRUSTED_ORIGINS",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "False False ['http://203.0.113.10']"


def test_secure_cookies_default_on_outside_debug():
    result = load_settings(PRODUCTION_ENV, "settings.SESSION_COOKIE_SECURE")
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "True"


def test_logs_go_to_stdout():
    handler = settings.LOGGING["handlers"]["stdout"]
    assert handler["stream"] == "ext://sys.stdout"
    assert settings.LOGGING["root"]["handlers"] == ["stdout"]
    assert "filename" not in str(settings.LOGGING)
