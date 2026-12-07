"""
Operational endpoints and request logging: the app's contract with its runtime.

- GET /healthz -> 200 {"status": "ok"} when the database answers, else 503.
- GET /metrics -> Prometheus text format (django-prometheus registry).

Both are answered by middleware placed ahead of SecurityMiddleware/CommonMiddleware,
so they skip ALLOWED_HOSTS validation, sessions, CSRF and authentication. Callers
reach them under internal host names (127.0.0.1, host.docker.internal, app:8000).
Public access to /metrics is blocked by the host nginx configuration.
"""

import logging
import time
from collections.abc import Callable

from django.db import connection
from django.http import HttpRequest, HttpResponse, JsonResponse
from django_prometheus.exports import ExportToDjangoView

health_logger = logging.getLogger("ims.health")
request_logger = logging.getLogger("ims.request")


def database_ok() -> bool:
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
    except Exception:  # any failure means "cannot serve requests"
        health_logger.warning("Health check: database unavailable", exc_info=True)
        return False
    return True


def healthz(request: HttpRequest) -> HttpResponse:
    if database_ok():
        return JsonResponse({"status": "ok"})
    return JsonResponse({"status": "error"}, status=503)


def metrics(request: HttpRequest) -> HttpResponse:
    return ExportToDjangoView(request)


class OperabilityEndpointsMiddleware:
    routes: dict[str, Callable[[HttpRequest], HttpResponse]] = {
        "/healthz": healthz,
        "/metrics": metrics,
    }

    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        handler = self.routes.get(request.path_info)
        if handler is not None and request.method in ("GET", "HEAD"):
            return handler(request)
        return self.get_response(request)


class RequestLoggingMiddleware:
    """Write one stdout line per request: method, path, status, duration."""

    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        started = time.perf_counter()
        response = self.get_response(request)
        duration_ms = (time.perf_counter() - started) * 1000
        # request.path deliberately excludes the query string, which may carry data.
        request_logger.info(
            "%s %s %s %.1fms", request.method, request.path, response.status_code, duration_ms
        )
        return response
