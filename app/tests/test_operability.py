"""Health, metrics and request logging (app-operability spec)."""

import logging

import pytest
from django.db import OperationalError, connection


@pytest.mark.django_db
def test_healthz_ok_without_login(client):
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


@pytest.mark.django_db
def test_healthz_reports_database_down(client, monkeypatch):
    def unavailable(*args, **kwargs):
        raise OperationalError("database unavailable")

    monkeypatch.setattr(connection, "ensure_connection", unavailable)
    response = client.get("/healthz")
    assert response.status_code == 503
    assert response.json() == {"status": "error"}


@pytest.mark.django_db
@pytest.mark.parametrize("host", ["127.0.0.1", "host.docker.internal", "app:8000"])
def test_healthz_answers_internal_host_names(client, host):
    # The deploy gate, blackbox probe and Prometheus use host names that are not in
    # ALLOWED_HOSTS; the endpoint must still answer.
    response = client.get("/healthz", HTTP_HOST=host)
    assert response.status_code == 200


@pytest.mark.django_db
def test_metrics_exposes_prometheus_format(client):
    client.get("/accounts/login/")  # make sure a response-by-status sample exists
    response = client.get("/metrics", HTTP_HOST="app:8000")
    assert response.status_code == 200
    body = response.content.decode()
    assert "django_http_responses_total_by_status" in body
    assert 'status="200"' in body


@pytest.mark.django_db
def test_metrics_includes_database_metrics(client, user):
    response = client.get("/metrics")
    assert "django_db_execute_total" in response.content.decode()


@pytest.mark.django_db
def test_request_is_logged_with_method_path_status_duration(client, caplog):
    with caplog.at_level(logging.INFO, logger="ims.request"):
        client.get("/accounts/login/?next=/secret-query")
    messages = [r.getMessage() for r in caplog.records if r.name == "ims.request"]
    assert len(messages) == 1
    method, path, status, duration = messages[0].split(" ")
    assert (method, path, status) == ("GET", "/accounts/login/", "200")
    assert duration.endswith("ms")
    assert "secret-query" not in messages[0]
