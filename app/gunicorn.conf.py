"""gunicorn settings for the container (loaded automatically from the working directory).

The memory budget in docs/architecture.md assumes 2 workers in a 384 MB container.
"""

import os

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
