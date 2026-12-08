# syntax=docker/dockerfile:1
#
# Crafty Yarn IMS app image.
#   builder: resolves and builds every dependency as a wheel
#   runtime: slim Python with only those wheels, the app code and collected static
#            files, running gunicorn as an unprivileged user
#
# Build:  docker build -t ims:local --build-arg GIT_SHA=$(git rev-parse HEAD) app/

ARG PYTHON_IMAGE=python:3.12-slim

# --------------------------------------------------------------------------------------
FROM ${PYTHON_IMAGE} AS builder

ENV PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /build
COPY requirements.txt .
RUN pip wheel --wheel-dir /wheels -r requirements.txt

# --------------------------------------------------------------------------------------
FROM ${PYTHON_IMAGE} AS runtime

ARG GIT_SHA=unknown
LABEL org.opencontainers.image.title="crafty-yarn-ims" \
      org.opencontainers.image.revision="${GIT_SHA}"

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1 \
    GUNICORN_WORKERS=2

# Debian security updates published after the base image was built (e.g. openssl,
# zstd). The pipeline rebuilds this stage without cache (no-cache-filters: runtime),
# so every build picks up the current fixes; the Trivy scan then sees patched packages.
RUN apt-get update \
 && apt-get upgrade -y --no-install-recommends \
 && rm -rf /var/lib/apt/lists/*

# Unprivileged runtime user with a fixed UID/GID.
RUN groupadd --system --gid 10001 app \
 && useradd --system --uid 10001 --gid app --no-create-home --shell /usr/sbin/nologin app

WORKDIR /app

# Install from the builder's wheels only (no index, no compiler in this stage). The
# bind mount keeps the wheels out of the final image layers.
COPY requirements.txt .
RUN --mount=type=bind,from=builder,source=/wheels,target=/wheels \
    pip install --no-index --find-links=/wheels -r requirements.txt

# App code stays owned by root, so the app user can read it but not modify it.
COPY . .

# collectstatic needs settings to load. DJANGO_DEBUG=true applies only to this command,
# so the build needs no secret or database values; nothing is persisted into ENV.
RUN DJANGO_DEBUG=true DJANGO_ENV_FILE=/nonexistent python manage.py collectstatic --noinput

USER app:app
EXPOSE 8000

# Exit non-zero on a connection error or any non-2xx response (503 when the DB is down).
HEALTHCHECK --interval=15s --timeout=5s --start-period=20s --retries=3 \
  CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=4)"]

# gunicorn runs as PID 1 and receives SIGTERM directly. Its settings (bind address,
# GUNICORN_WORKERS, timeouts, worker recycling) live in /app/gunicorn.conf.py, which
# gunicorn loads automatically from the working directory.
CMD ["gunicorn", "ims.wsgi:application"]
