"""Notifications des plateformes de facturation électronique (repris de test_webhook_view du studio)."""

import hashlib
import hmac
import json
import time

import pytest
from django.urls import reverse

from apps.einvoicing.models import EInvoiceRecord
from apps.einvoicing.tests.test_lifecycle import make_record

pytestmark = pytest.mark.django_db
SECRET = "whsec_unit_test"


@pytest.fixture
def platform(settings):
    settings.INVOICING = {"PDP": {"PROVIDER": "b2brouter", "WEBHOOK_SECRET": SECRET, "SANDBOX": True}}


def signed(body: dict, secret: str = SECRET) -> tuple[bytes, str]:
    raw = json.dumps(body).encode("utf-8")
    ts = int(time.time())
    signature = hmac.new(secret.encode(), f"{ts}.".encode() + raw, hashlib.sha256).hexdigest()
    return raw, f"t={ts},s={signature}"


def post(client, raw: bytes, header: str, provider="b2brouter"):
    url = reverse("storefront:einvoicing_webhook", args=[provider])
    return client.post(url, raw, content_type="application/json", HTTP_X_B2BROUTER_SIGNATURE=header)


def test_route_is_closed_without_platform(client):
    raw, header = signed({"data": {"invoice_id": "x", "state": "RECUE"}})
    assert post(client, raw, header).status_code == 404


def test_other_provider_than_configured_is_refused(client, platform):
    raw, header = signed({})
    assert post(client, raw, header, provider="iopole").status_code == 404


def test_invalid_signature_returns_403(client, platform):
    raw, header = signed({"data": {"invoice_id": "x", "state": "RECUE"}}, secret="autre")
    assert post(client, raw, header).status_code == 403


def test_valid_signature_records_state(client, platform):
    record = make_record()
    EInvoiceRecord.objects.filter(pk=record.pk).update(external_id="inv_xyz", provider="b2brouter")
    raw, header = signed({"event": "invoice.delivered", "data": {"invoice_id": "inv_xyz", "state": "RECUE"}})
    assert post(client, raw, header).status_code == 204
    record.refresh_from_db()
    assert record.lifecycle_state == "DELIVERED"
    assert record.events.get().source == "pdp.b2brouter.webhook"


def test_unknown_invoice_returns_204(client, platform):
    raw, header = signed({"data": {"invoice_id": "inconnu", "state": "RECUE"}})
    assert post(client, raw, header).status_code == 204
