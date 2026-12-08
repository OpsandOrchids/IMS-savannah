"""gunicorn settings for the container (loaded automatically from the working directory).

The memory budget in docs/architecture.md assumes 2 workers in a 384 MB container.
"""

import os
import shutil

bind = "0.0.0.0:8000"
workers = int(os.environ.get("GUNICORN_WORKERS", "2"))

# Heartbeat files in RAM rather than on the container's overlay filesystem.
worker_tmp_dir = "/dev/shm"

timeout = 30
graceful_timeout = 20
keepalive = 5

# Recycle workers periodically so slow memory growth cannot reach the container limit.
max_requests = 1000
max_requests_jitter = 100

# The app's RequestLoggingMiddleware logs every request to stdout, so gunicorn's own
# access log stays off; its error log goes to stderr.
accesslog = None
errorlog = "-"
loglevel = os.environ.get("GUNICORN_LOG_LEVEL", "info")

# --- Prometheus metrics across workers ------------------------------------------------
# Each worker is a separate process with its own counters, and a scrape of /metrics
# reaches only one of them. In prometheus_client's multiprocess mode every worker
# writes its values to files in a shared directory, and /metrics (django-prometheus)
# adds up all workers' files. The mode is switched on here, in the gunicorn master,
# so it applies to the web server only: manage.py commands (migrate, shell) and the
# tests keep the normal single-process registry.
PROMETHEUS_MULTIPROC_DIR = "/dev/shm/prometheus-multiproc"


def on_starting(server):
    """Master startup, before any worker forks: start with an empty directory."""
    shutil.rmtree(PROMETHEUS_MULTIPROC_DIR, ignore_errors=True)
    os.makedirs(PROMETHEUS_MULTIPROC_DIR)
    # Workers inherit the master's environment when they fork.
    os.environ["PROMETHEUS_MULTIPROC_DIR"] = PROMETHEUS_MULTIPROC_DIR


def child_exit(server, worker):
    """A worker exited (crash, timeout, or max_requests recycling): drop its gauges."""
    from prometheus_client import multiprocess

    multiprocess.mark_process_dead(worker.pid)
