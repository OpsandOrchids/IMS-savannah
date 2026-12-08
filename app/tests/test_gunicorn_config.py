"""gunicorn.conf.py: Prometheus multiprocess mode for the web workers (change 5)."""

import importlib.util
import os
from pathlib import Path

import pytest

CONF_PATH = Path(__file__).resolve().parent.parent / "gunicorn.conf.py"


@pytest.fixture
def gunicorn_conf():
    spec = importlib.util.spec_from_file_location("gunicorn_conf", CONF_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_loading_the_config_does_not_enable_multiprocess_mode(monkeypatch):
    # Only the master's on_starting hook switches the mode on; manage.py commands and
    # the test process must keep the normal registry.
    monkeypatch.delenv("PROMETHEUS_MULTIPROC_DIR", raising=False)
    spec = importlib.util.spec_from_file_location("gunicorn_conf", CONF_PATH)
    spec.loader.exec_module(importlib.util.module_from_spec(spec))
    assert "PROMETHEUS_MULTIPROC_DIR" not in os.environ


def test_on_starting_empties_the_directory_and_sets_the_variable(
    gunicorn_conf, monkeypatch, tmp_path
):
    metrics_dir = tmp_path / "prometheus-multiproc"
    metrics_dir.mkdir()
    (metrics_dir / "counter_123.db").write_bytes(b"left over from a previous run")
    monkeypatch.setattr(gunicorn_conf, "PROMETHEUS_MULTIPROC_DIR", str(metrics_dir))
    monkeypatch.setenv("PROMETHEUS_MULTIPROC_DIR", "placeholder")  # restored afterwards

    gunicorn_conf.on_starting(server=None)

    assert metrics_dir.is_dir()
    assert list(metrics_dir.iterdir()) == []
    assert os.environ["PROMETHEUS_MULTIPROC_DIR"] == str(metrics_dir)


def test_child_exit_marks_the_worker_dead(gunicorn_conf, monkeypatch):
    calls = []
    from prometheus_client import multiprocess

    monkeypatch.setattr(multiprocess, "mark_process_dead", calls.append)

    class Worker:
        pid = 4242

    gunicorn_conf.child_exit(server=None, worker=Worker())
    assert calls == [4242]


def test_metrics_endpoint_serves_in_multiprocess_mode(client, monkeypatch, tmp_path):
    # With the variable set, /metrics aggregates the workers' files instead of the
    # in-process registry; an empty directory must still give a valid response.
    monkeypatch.setenv("PROMETHEUS_MULTIPROC_DIR", str(tmp_path))
    response = client.get("/metrics")
    assert response.status_code == 200
    assert response["Content-Type"].startswith("text/plain")
