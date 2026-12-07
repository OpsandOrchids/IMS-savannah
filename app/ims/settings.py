"""
Settings for the Crafty Yarn IMS.

Every environment-specific value comes from environment variables (see
.env.example and docs/architecture.md, "Cross-change contract"). The settings fail
closed: DJANGO_DEBUG defaults to false, and in non-debug mode a missing secret key,
allowed-hosts list or database setting stops startup with an error naming the
variable.
"""

import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent


# --------------------------------------------------------------------------------------
# Environment helpers
# --------------------------------------------------------------------------------------
def _load_env_file(path: Path) -> None:
    """Load KEY=VALUE pairs from a local .env file without overriding real env vars.

    Only a convenience for local development. Containers get their environment from
    docker compose, and the image never contains a .env file.
    """
    if not path.is_file():
        return
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip().removeprefix("export ").strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        os.environ.setdefault(key, value)


_load_env_file(Path(os.environ.get("DJANGO_ENV_FILE", BASE_DIR / ".env")))


def env_bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name, "").strip().lower()
    if not raw:
        return default
    if raw in {"1", "true", "yes", "on"}:
        return True
    if raw in {"0", "false", "no", "off"}:
        return False
    raise ImproperlyConfigured(f"{name} must be true or false, got {raw!r}.")


def env_list(value: str) -> list[str]:
    return [item.strip() for item in value.split(",") if item.strip()]


DEBUG = env_bool("DJANGO_DEBUG", default=False)


def env_required(name: str, debug_default: str | None = None) -> str:
    """Return a required variable; only debug mode may fall back to a local default."""
    value = os.environ.get(name, "").strip()
    if value:
        return value
    if DEBUG and debug_default is not None:
        return debug_default
    raise ImproperlyConfigured(
        f"Environment variable {name} is required when DJANGO_DEBUG is false."
    )


# --------------------------------------------------------------------------------------
# Core
# --------------------------------------------------------------------------------------
SECRET_KEY = env_required("DJANGO_SECRET_KEY", debug_default="insecure-local-development-key")
ALLOWED_HOSTS = env_list(
    env_required("DJANGO_ALLOWED_HOSTS", debug_default="localhost,127.0.0.1")
)
CSRF_TRUSTED_ORIGINS = env_list(os.environ.get("DJANGO_CSRF_TRUSTED_ORIGINS", ""))

# Secure cookies default to on outside debug mode. The plain-HTTP deployment (no TLS,
# an accepted risk) sets DJANGO_SECURE_COOKIES=false explicitly. Enabling TLS later is
# a config change, not a code change.
SECURE_COOKIES = env_bool("DJANGO_SECURE_COOKIES", default=not DEBUG)
SESSION_COOKIE_SECURE = SECURE_COOKIES
CSRF_COOKIE_SECURE = SECURE_COOKIES
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

INSTALLED_APPS = [
    "django_prometheus",
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "inventory",
]

MIDDLEWARE = [
    # Outermost: counts every request, including /healthz and /metrics.
    "django_prometheus.middleware.PrometheusBeforeMiddleware",
    "ims.operability.RequestLoggingMiddleware",
    # Answers /healthz and /metrics before host validation, sessions and auth, so the
    # deploy health gate, the blackbox probe and Prometheus can reach them under any
    # Host header (127.0.0.1, host.docker.internal, app:8000).
    "ims.operability.OperabilityEndpointsMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "django_prometheus.middleware.PrometheusAfterMiddleware",
]

ROOT_URLCONF = "ims.urls"
WSGI_APPLICATION = "ims.wsgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

# --------------------------------------------------------------------------------------
# Database
# --------------------------------------------------------------------------------------
DATABASES = {
    "default": {
        # The django-prometheus wrapper adds query and connection metrics.
        "ENGINE": "django_prometheus.db.backends.postgresql",
        "HOST": env_required("POSTGRES_HOST", debug_default="localhost"),
        "PORT": os.environ.get("POSTGRES_PORT", "5432"),
        "NAME": env_required("POSTGRES_DB", debug_default="ims"),
        "USER": env_required("POSTGRES_USER", debug_default="ims"),
        "PASSWORD": env_required("POSTGRES_PASSWORD", debug_default="ims"),
        "CONN_MAX_AGE": 60,
        "CONN_HEALTH_CHECKS": True,
        # Keeps /healthz under its 5-second budget when the database is unreachable.
        "OPTIONS": {"connect_timeout": 3},
    }
}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# --------------------------------------------------------------------------------------
# Auth
# --------------------------------------------------------------------------------------
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]
LOGIN_URL = "login"
LOGIN_REDIRECT_URL = "inventory:product_list"
LOGOUT_REDIRECT_URL = "login"

# --------------------------------------------------------------------------------------
# I18N
# --------------------------------------------------------------------------------------
LANGUAGE_CODE = "en-gb"
TIME_ZONE = os.environ.get("DJANGO_TIME_ZONE", "UTC")
USE_I18N = True
USE_TZ = True

# --------------------------------------------------------------------------------------
# Static files (served by the app through whitenoise; no shared volume with nginx)
# --------------------------------------------------------------------------------------
STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedStaticFilesStorage"},
}

# --------------------------------------------------------------------------------------
# Metrics
# --------------------------------------------------------------------------------------
# Don't query the database for migration metrics at import time; startup (and the
# settings tests) must not depend on database availability.
PROMETHEUS_EXPORT_MIGRATIONS = False

# --------------------------------------------------------------------------------------
# Logging: everything to stdout; no log files inside the container.
# --------------------------------------------------------------------------------------
LOG_LEVEL = os.environ.get("DJANGO_LOG_LEVEL", "INFO").upper()
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "plain": {"format": "%(asctime)s %(levelname)s %(name)s %(message)s"},
    },
    "handlers": {
        "stdout": {
            "class": "logging.StreamHandler",
            "stream": "ext://sys.stdout",
            "formatter": "plain",
        },
    },
    "root": {"handlers": ["stdout"], "level": LOG_LEVEL},
    "loggers": {
        # Replace Django's default stderr/mail handlers with stdout only.
        "django": {"handlers": ["stdout"], "level": LOG_LEVEL, "propagate": False},
        # ims.request already logs every request; avoid duplicate runserver lines.
        "django.server": {"handlers": ["stdout"], "level": "WARNING", "propagate": False},
    },
}
