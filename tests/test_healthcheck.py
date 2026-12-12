"""Contrôle de santé du conteneur (config/healthcheck.py) : en-tête Host accepté par Django."""

import http.server
import threading

import pytest

from config import healthcheck


@pytest.mark.parametrize(
    ("allowed", "expected"),
    [
        ("staging.sbtransak-guyane.fr", "staging.sbtransak-guyane.fr"),
        ("sbtransak-guyane.fr,www.sbtransak-guyane.fr", "sbtransak-guyane.fr"),
        (" .sbtransak-guyane.fr", "sbtransak-guyane.fr"),
        ("*,exemple.fr", "exemple.fr"),
        ("", "localhost"),
    ],
)
def test_probe_host_is_the_first_real_allowed_name(allowed, expected):
    assert healthcheck.probe_host(allowed) == expected


@pytest.fixture
def stub():
    seen = {}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802 (nom imposé par http.server)
            seen["host"], seen["path"] = self.headers["Host"], self.path
            self.send_response(200 if self.path == "/readyz" else 500)
            self.end_headers()

        def log_message(self, *args):
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server.server_port, seen
    server.shutdown()


def test_check_sends_the_allowed_host_and_reads_the_status(stub):
    port, seen = stub
    assert healthcheck.check("readyz", "staging.sbtransak-guyane.fr", port=port)
    assert seen == {"host": "staging.sbtransak-guyane.fr", "path": "/readyz"}
    assert not healthcheck.check("healthz", "staging.sbtransak-guyane.fr", port=port)


def test_unreachable_server_is_unhealthy():
    assert not healthcheck.check("healthz", "exemple.fr", port=1, timeout=0.5)


@pytest.mark.django_db
def test_django_accepts_the_probe_host(client, settings):
    settings.ALLOWED_HOSTS = ["staging.sbtransak-guyane.fr"]
    host = healthcheck.probe_host(",".join(settings.ALLOWED_HOSTS))
    assert client.get("/readyz", headers={"host": host}).status_code == 200
    client.raise_request_exception = False
    assert client.get("/readyz", headers={"host": "127.0.0.1"}).status_code >= 400  # d'où l'en-tête Host


def test_unknown_path_is_a_usage_error():
    assert healthcheck.main(["healthcheck", "admin"]) == 2
