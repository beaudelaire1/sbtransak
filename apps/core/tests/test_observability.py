"""Journaux et suivi d'erreurs : aucun jeton d'URL ni donnée personnelle ne sort de l'application."""

import logging

import pytest
import sentry_sdk

from apps.core.logging import JsonFormatter
from apps.core.redaction import redact
from config import sentry


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("/paiement/tok123/", "/paiement/***/"),
        ("GET /fichiers/abc.def/?x=1", "GET /fichiers/***/?x=1"),
        ("/compte/password/reset/key/1-abc/", "/compte/password/reset/key/***/"),
        ("/compte/confirm-email/MTI:xyz/", "/compte/confirm-email/***/"),
        ("/vehicules/toyota-hilux/", "/vehicules/toyota-hilux/"),
        (None, None),
    ],
)
def test_redact(raw, expected):
    assert redact(raw) == expected


def test_json_log_hides_url_tokens():
    record = logging.LogRecord(
        "django.request", logging.WARNING, __file__, 1, "Not Found: %s", ("/paiement/tok/",), None
    )
    assert "tok" not in JsonFormatter().format(record)


def test_before_send_strips_tokens_bodies_and_identity():
    event = {
        "request": {
            "url": "https://sbtransak.example/paiement/tok/",
            "query_string": "next=/fichiers/sig/",
            "data": {"first_name": "Jean"},
            "cookies": {"sessionid": "s"},
            "headers": {
                "Referer": "https://sbtransak.example/paiement/tok/",
                "X-Forwarded-For": "203.0.113.7",
            },
        },
        "user": {"ip_address": "203.0.113.7"},
        "logentry": {
            "message": "Not Found: %s",
            "params": ["/paiement/tok/"],
            "formatted": "Not Found: /paiement/tok/",
        },
        "exception": {"values": [{"type": "Http404", "value": "/fichiers/sig/"}]},
        "breadcrumbs": {"values": [{"message": "GET /paiement/tok/", "data": {"url": "/fichiers/sig/"}}]},
    }
    out = sentry.before_send(event, {})
    assert "tok" not in str(out) and "sig" not in str(out)
    assert "data" not in out["request"] and "cookies" not in out["request"] and "user" not in out
    assert out["request"]["headers"]["X-Forwarded-For"] == "[Filtered]"


def test_sentry_is_off_without_dsn():
    assert sentry.init(dsn="", environment="test", release=None, traces_sample_rate=0.0) is False


def test_sentry_options_are_privacy_preserving():
    sent = []
    try:
        assert sentry.init(
            dsn="https://k@o1.ingest.de.sentry.io/1",
            environment="test",
            release="abc",
            traces_sample_rate=0.0,
        )
        client = sentry_sdk.get_client()
        client.transport.capture_envelope = sent.append  # rien ne part sur le réseau
        assert client.options["send_default_pii"] is False
        assert client.options["include_local_variables"] is False
        assert client.options["max_request_body_size"] == "never"
        logging.getLogger("apps.test").error("Échec sur /paiement/tok/")
        sentry_sdk.flush()
        assert sent and "tok" not in str(sent[0].items[0].payload.json)
    finally:
        sentry_sdk.init()  # client inactif : n'affecte pas les autres tests
