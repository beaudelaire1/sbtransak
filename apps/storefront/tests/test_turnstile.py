"""Vérification anti-robot Cloudflare Turnstile sur les formulaires publics."""

import json
import os
import subprocess
import sys
from unittest import mock

import pytest
import requests
from django.urls import reverse

from apps.crm.models import Inquiry
from apps.storefront.forms import HumanCheckMixin
from apps.storefront.tests.test_storefront import VALID

pytestmark = pytest.mark.django_db
SITEVERIFY = "requests.post"  # importé à l'appel par TurnstileVerifier


@pytest.fixture
def turnstile(settings):
    settings.TURNSTILE_SITE_KEY = "0x4AAAAAAA-site"
    settings.TURNSTILE_SECRET_KEY = "0x4AAAAAAA-secret"


def _answer(payload, status=200):
    response = mock.Mock(status_code=status)
    response.json.return_value = payload
    return response


def test_disabled_without_keys(client):
    html = client.get(reverse("storefront:contact")).content.decode()
    assert "data-turnstile-sitekey" not in html and "challenges.cloudflare.com" not in html
    with mock.patch(SITEVERIFY) as post:
        client.post(reverse("storefront:contact"), VALID)
    post.assert_not_called()
    assert Inquiry.objects.count() == 1


def test_widget_and_script_are_rendered(client, turnstile):
    html = client.get(reverse("storefront:contact")).content.decode()
    assert 'data-turnstile-sitekey="0x4AAAAAAA-site"' in html
    assert "turnstile/v0/api.js?render=explicit&amp;onload=sbTurnstileReady" in html
    assert "secret" not in html


def test_valid_token_is_checked_with_client_ip(client, turnstile):
    with mock.patch(SITEVERIFY, return_value=_answer({"success": True, "hostname": "testserver"})) as post:
        client.post(
            reverse("storefront:contact"),
            VALID | {"cf-turnstile-response": "jeton"},
            REMOTE_ADDR="203.0.113.7",
        )
    sent = post.call_args.kwargs["data"]
    assert sent["response"] == "jeton" and sent["secret"] == "0x4AAAAAAA-secret"
    assert sent["remoteip"] == "203.0.113.7" and post.call_args.kwargs["timeout"] == 5
    assert Inquiry.objects.count() == 1


@pytest.mark.parametrize(
    "payload",
    [
        {"success": False, "error-codes": ["invalid-input-response"]},
        {"success": False, "error-codes": ["timeout-or-duplicate"]},
        {"success": True, "hostname": "autre-site.example"},  # jeton émis pour un autre domaine
    ],
)
def test_rejected_token_creates_nothing(client, turnstile, payload):
    with mock.patch(SITEVERIFY, return_value=_answer(payload)):
        response = client.post(
            reverse("storefront:contact"),
            VALID | {"cf-turnstile-response": "jeton"},
            headers={"HX-Request": "true"},
        )
    assert (
        response.status_code == 422
        and HumanCheckMixin.HUMAN_CHECK_ERROR.replace("'", "&#x27;") in response.content.decode()
    )
    assert Inquiry.objects.count() == 0


def test_missing_token_is_refused_without_calling_cloudflare(client, turnstile):
    with mock.patch(SITEVERIFY) as post:
        client.post(reverse("storefront:contact"), VALID)
    post.assert_not_called()
    assert Inquiry.objects.count() == 0


def test_token_is_kept_while_other_fields_are_invalid(client, turnstile):
    with mock.patch(SITEVERIFY) as post:
        client.post(
            reverse("storefront:contact"), VALID | {"first_name": "", "cf-turnstile-response": "jeton"}
        )
    post.assert_not_called()  # le jeton, à usage unique, n'est pas consommé pour rien


def test_cloudflare_outage_lets_the_request_through_and_warns(client, turnstile, caplog):
    with mock.patch(SITEVERIFY, side_effect=requests.ConnectionError) as post:
        client.post(reverse("storefront:contact"), VALID | {"cf-turnstile-response": "jeton"})
    assert post.call_count == 2  # une nouvelle tentative, même clé d'idempotence
    first, second = (c.kwargs["data"]["idempotency_key"] for c in post.call_args_list)
    assert first == second
    assert Inquiry.objects.count() == 1 and "Turnstile indisponible" in caplog.text


def test_product_inquiry_form_is_protected_too(client, turnstile):
    with mock.patch(SITEVERIFY) as post:
        response = client.post(
            reverse("storefront:inquiry"),
            {
                "kind": "CALLBACK",
                "first_name": "Léa",
                "last_name": "Martin",
                "phone": "0694123456",
                "consent": "on",
            },
        )
    post.assert_not_called()
    assert response.status_code == 422 and Inquiry.objects.count() == 0


def _csp_with(env_extra):
    env = {**os.environ, "DJANGO_SETTINGS_MODULE": "config.settings.test", **env_extra}
    code = (
        "import django, json; django.setup(); from django.conf import settings as s; "
        "csp = s.SECURE_CSP; "
        "print(json.dumps({k: [str(v) for v in vs] for k, vs in csp.items() if isinstance(vs, list)}))"
    )
    # Les réglages sont lus au démarrage : un processus neuf par configuration (commande fixe).
    out = subprocess.run(  # noqa: S603
        [sys.executable, "-c", code], env=env, capture_output=True, text=True, check=True
    )
    return json.loads(out.stdout.strip().splitlines()[-1])


def test_csp_allows_cloudflare_only_when_configured():
    off = _csp_with({"TURNSTILE_SITE_KEY": "", "TURNSTILE_SECRET_KEY": ""})
    on = _csp_with({"TURNSTILE_SITE_KEY": "s", "TURNSTILE_SECRET_KEY": "k"})
    host = "https://challenges.cloudflare.com"
    assert host not in off["script-src"] and host not in off["frame-src"]
    assert host in on["script-src"] and host in on["frame-src"] and host not in on["connect-src"]
