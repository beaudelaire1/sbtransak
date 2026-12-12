"""Dépôt sur une plateforme et notifications (repris de test_pdp_services du studio), sans réseau."""

from datetime import UTC, datetime
from unittest import mock

import pytest
from django.test import override_settings

from apps.core.errors import IntegrationNotConfigured
from apps.einvoicing.domain.codelists import LifecycleState
from apps.einvoicing.pdp import PDPClient, PDPSubmission, PDPValidationError, get_pdp_client
from apps.einvoicing.services.issuance import build_facturx, register_issued
from apps.einvoicing.services.lifecycle import verify_chain
from apps.einvoicing.services.transmission import submit_to_pdp
from apps.einvoicing.tests.documents import BUYER_COMPANY, document
from apps.einvoicing.tests.test_facturx_assembly import blank_pdf
from apps.einvoicing.tests.test_lifecycle import make_record

pytestmark = pytest.mark.django_db
B2B = {
    "FACTURX_PROFILE": "EN16931",
    "PDP": {"PROVIDER": "b2brouter", "API_KEY": "cle-de-test", "SANDBOX": True},
}


class FakePDP(PDPClient):
    provider = "fake"

    def __init__(self, *, fail=False):
        self.fail = fail
        self.calls: list[tuple[str, int]] = []

    def submit_invoice(self, *, number, facturx_pdf):
        self.calls.append((number, len(facturx_pdf)))
        if self.fail:
            raise PDPValidationError("SIRET inconnu", provider="fake", status_code=422)
        return PDPSubmission(
            external_id="ext-1", state="DEPOSEE", accepted_at=datetime(2026, 12, 12, tzinfo=UTC)
        )

    def get_lifecycle(self, external_id):
        return []

    def lookup_directory(self, siren_or_siret):
        return None


def test_success_stores_external_id_and_chains_event():
    record = make_record()
    fake = FakePDP()
    submit_to_pdp(record.pk, client=fake)
    record.refresh_from_db()
    assert fake.calls == [("FAC-2026-00001", len(b"%PDF-1.7 test"))]
    assert (record.provider, record.external_id, record.lifecycle_state) == ("fake", "ext-1", "SUBMITTED")
    assert verify_chain(record.invoice_id) == (True, None)
    submit_to_pdp(record.pk, client=fake)  # idempotent
    assert len(fake.calls) == 1


def test_refusal_is_logged_and_reraised():
    record = make_record()
    with pytest.raises(PDPValidationError):
        submit_to_pdp(record.pk, client=FakePDP(fail=True))
    event = record.events.get()
    assert event.state == LifecycleState.FAILED
    assert event.payload["status_code"] == 422


def test_no_platform_means_no_client_and_no_network():
    with (
        mock.patch("requests.Session.request") as request,
        mock.patch("requests.Session.post") as post,
        pytest.raises(IntegrationNotConfigured),
    ):
        get_pdp_client()
    request.assert_not_called()
    post.assert_not_called()


def test_issued_b2b_invoice_is_not_queued_without_platform(django_capture_on_commit_callbacks):
    doc = document(buyer=BUYER_COMPANY)
    fx = build_facturx(blank_pdf(), doc)
    file_id = make_record(number="TMP-1").file_id
    with (
        mock.patch("requests.Session.request") as request,
        django_capture_on_commit_callbacks(execute=True) as callbacks,
    ):
        record = register_issued(doc, fx, file_id=file_id)
    assert callbacks == []
    request.assert_not_called()
    assert record.lifecycle_state == LifecycleState.ISSUED
    assert record.buyer_siret == "73282932000074"


@override_settings(INVOICING=B2B)
def test_issued_b2b_invoice_is_transmitted_when_platform_configured(django_capture_on_commit_callbacks):
    doc = document(buyer=BUYER_COMPANY)
    fx = build_facturx(blank_pdf(), doc)
    file_id = make_record(number="TMP-1").file_id
    fake = FakePDP()
    with (
        mock.patch("apps.einvoicing.services.transmission.get_pdp_client", return_value=fake),
        django_capture_on_commit_callbacks(execute=True) as callbacks,
    ):
        record = register_issued(doc, fx, file_id=file_id)
    assert len(callbacks) == 1
    assert fake.calls and fake.calls[0][0] == "FAC-2026-00001"
    record.refresh_from_db()
    assert record.external_id == "ext-1"


@override_settings(INVOICING=B2B)
def test_private_customer_is_never_transmitted(django_capture_on_commit_callbacks):
    doc = document()  # particulier : pas de SIRET, relève de l'e-reporting, pas du dépôt
    fx = build_facturx(blank_pdf(), doc)
    file_id = make_record(number="TMP-1").file_id
    with django_capture_on_commit_callbacks(execute=True) as callbacks:
        register_issued(doc, fx, file_id=file_id)
    assert callbacks == []
