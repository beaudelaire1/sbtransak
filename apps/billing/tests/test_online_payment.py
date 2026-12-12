"""Paiement en ligne (D-04, BR-43) : page de paiement, session, webhook signé et idempotent."""

import hashlib
import hmac
import json
import time
from decimal import Decimal
from unittest import mock

import pytest
from django.urls import reverse

from apps.billing import api as billing
from apps.billing.models import OnlinePayment, Payment, ProviderEvent
from apps.billing.tests.fixtures import configure_billing, confirmed_order, person, reference, stocked_part
from apps.core import api as core
from conftest import make_staff

pytestmark = pytest.mark.django_db

WEBHOOK_SECRET = "whsec_test_secret"  # noqa: S105 (tests uniquement)


@pytest.fixture
def boss(ctx_for):
    return ctx_for(make_staff("dir@example.test", "DIRECTION"))


@pytest.fixture
def order(boss):
    ref = reference(boss)
    configure_billing(boss)
    part = stocked_part(boss, ref, quantity=2)
    return confirmed_order(boss, person(boss), [(part.product_id, 2)])


@pytest.fixture
def stripe_on(settings, boss):
    settings.STRIPE_SECRET_KEY = "sk_test_x"
    settings.STRIPE_PUBLISHABLE_KEY = "pk_test_x"
    settings.STRIPE_WEBHOOK_SECRET = WEBHOOK_SECRET
    gate = core.get_gate("D-04")
    core.decide_gate(boss, code="D-04", decision="Stripe Checkout", expected_version=gate.version)


def signed(event: dict, *, secret=WEBHOOK_SECRET, at=None) -> tuple[bytes, str]:
    payload = json.dumps(event).encode()
    t = int(at or time.time())
    sig = hmac.new(secret.encode(), f"{t}.".encode() + payload, hashlib.sha256).hexdigest()
    return payload, f"t={t},v1={sig}"


def completed(session_id: str, amount_cents: int, event_id="evt_1") -> dict:
    return {
        "id": event_id,
        "type": "checkout.session.completed",
        "data": {
            "object": {
                "id": session_id,
                "payment_status": "paid",
                "amount_total": amount_cents,
                "currency": "eur",
            }
        },
    }


def test_payment_page_hidden_until_configured(client, order):
    token = billing.payment_token(order.id)
    page = client.get(reverse("storefront:payment", args=[token]))
    assert page.status_code == 200 and "pas encore activé" in page.content.decode()
    refused = client.post(reverse("storefront:payment", args=[token]))
    assert refused.status_code == 422 and OnlinePayment.objects.count() == 0
    assert client.get(reverse("storefront:payment", args=["forged"])).status_code == 404


def test_checkout_then_signed_webhook_records_payment_once(client, order, stripe_on):
    token = billing.payment_token(order.id)
    page = client.get(reverse("storefront:payment", args=[token]))
    body = page.content.decode()
    assert "par carte" in body and "100,00" in body
    fake = mock.Mock(status_code=200)
    fake.json.return_value = {"id": "cs_test_1", "client_secret": "cs_test_1_secret_abc"}
    with mock.patch("requests.post", return_value=fake) as post:
        response = client.post(reverse("storefront:payment", args=[token]))
    # Aucune redirection : le formulaire de carte s'affiche dans notre page, à la charte du site.
    html = response.content.decode()
    assert response.status_code == 200 and 'id="payment-element"' in html
    assert 'data-client-secret="cs_test_1_secret_abc"' in html and 'data-stripe-key="pk_test_x"' in html
    assert '<script src="https://js.stripe.com/endive/stripe.js"></script>' in html
    csp = response["Content-Security-Policy"]
    assert "https://js.stripe.com" in csp and "frame-src" in csp and "https://api.stripe.com" in csp
    sent = post.call_args.kwargs["data"]
    assert sent["ui_mode"] == "elements" and "success_url" not in sent
    assert sent["return_url"].endswith(
        reverse("storefront:payment_success", args=[token]) + "?session_id={CHECKOUT_SESSION_ID}"
    )
    assert post.call_args.kwargs["headers"]["Stripe-Version"] == "2026-11-18.endive"
    assert sent["line_items[0][price_data][unit_amount]"] == "10000" and sent["client_reference_id"] == str(
        order.id
    )
    # Le reste du site garde la politique stricte, sans Stripe.
    assert "stripe" not in client.get(reverse("storefront:home"))["Content-Security-Policy"]

    # Le retour navigateur n'enregistre rien.
    client.get(reverse("storefront:payment_success", args=[token]))
    assert Payment.objects.count() == 0

    payload, header = signed(completed("cs_test_1", 10000))
    url = reverse("storefront:stripe_webhook")
    first = client.post(url, payload, content_type="application/json", headers={"Stripe-Signature": header})
    again = client.post(url, payload, content_type="application/json", headers={"Stripe-Signature": header})
    assert first.content == b"processed" and again.content == b"duplicate"
    payment = Payment.objects.get()
    assert payment.amount == Decimal("100.00") and payment.method == "CARD"
    assert OnlinePayment.objects.get().status == "PAID" and ProviderEvent.objects.count() == 1
    assert billing.order_finance(order.id).payment_status == "PAID"


def test_webhook_rejects_bad_or_stale_signature(client, order, stripe_on):
    url = reverse("storefront:stripe_webhook")
    payload, header = signed(completed("cs_x", 100), secret="whsec_other")
    assert (
        client.post(
            url, payload, content_type="application/json", headers={"Stripe-Signature": header}
        ).status_code
        == 400
    )
    payload, header = signed(completed("cs_x", 100), at=time.time() - 3600)
    assert (
        client.post(
            url, payload, content_type="application/json", headers={"Stripe-Signature": header}
        ).status_code
        == 400
    )
    assert ProviderEvent.objects.count() == 0


def test_webhook_unavailable_without_keys(client):
    payload, header = signed(completed("cs_x", 100))
    response = client.post(
        reverse("storefront:stripe_webhook"),
        payload,
        content_type="application/json",
        headers={"Stripe-Signature": header},
    )
    assert response.status_code == 503


def _checkout(client, order, session_id):
    fake = mock.Mock(status_code=200)
    fake.json.return_value = {"id": session_id, "client_secret": f"{session_id}_secret_x"}
    with mock.patch("requests.post", return_value=fake) as post:
        response = client.post(reverse("storefront:payment", args=[billing.payment_token(order.id)]))
    return response, post


def _webhook(client, event):
    payload, header = signed(event)
    return client.post(
        reverse("storefront:stripe_webhook"),
        payload,
        content_type="application/json",
        headers={"Stripe-Signature": header},
    )


def test_new_checkout_closes_the_previous_open_session(client, order, stripe_on):
    _checkout(client, order, "cs_first")
    response, post = _checkout(client, order, "cs_second")
    assert (
        response.status_code == 200 and 'data-client-secret="cs_second_secret_x"' in response.content.decode()
    )
    urls = [c.args[0] for c in post.call_args_list]
    assert urls[0].endswith("/checkout/sessions/cs_first/expire") and urls[1].endswith("/checkout/sessions")
    statuses = dict(OnlinePayment.objects.values_list("session_id", "status"))
    assert statuses == {"cs_first": "EXPIRED", "cs_second": "OPEN"}


def test_checkout_refused_while_a_paid_session_awaits_its_webhook(client, order, stripe_on):
    _checkout(client, order, "cs_paid")
    refused = mock.Mock(status_code=400)
    current = mock.Mock(status_code=200)
    current.json.return_value = {"id": "cs_paid", "status": "complete"}
    with mock.patch("requests.post", return_value=refused), mock.patch("requests.get", return_value=current):
        response = client.post(reverse("storefront:payment", args=[billing.payment_token(order.id)]))
    assert response.status_code == 422 and "aboutir" in response.content.decode()
    assert OnlinePayment.objects.count() == 1


def test_failed_processing_is_retried_by_the_provider(client, order, stripe_on):
    _checkout(client, order, "cs_retry")
    failing = mock.patch("apps.billing.services.online.record_online_payment", side_effect=RuntimeError("db"))
    with failing, pytest.raises(RuntimeError):
        _webhook(client, completed("cs_retry", 10000, event_id="evt_retry"))
    assert Payment.objects.count() == 0 and ProviderEvent.objects.get().processed_at is None
    retry = _webhook(client, completed("cs_retry", 10000, event_id="evt_retry"))
    assert retry.content == b"processed" and Payment.objects.get().amount == Decimal("100.00")


def test_amount_mismatch_is_not_recorded_and_raises_an_alert(client, order, stripe_on):
    from datetime import timedelta

    from apps.billing.operations import payment_issues
    from apps.core import time as core_time

    _checkout(client, order, "cs_odd")
    assert _webhook(client, completed("cs_odd", 5000, event_id="evt_odd")).content == b"anomaly"
    assert Payment.objects.count() == 0
    ProviderEvent.objects.update(created_at=core_time.now() - timedelta(minutes=20))
    assert [code for code, _, _ in payment_issues()] == ["payment_events_unprocessed"]


def test_paid_twice_is_recorded_and_flagged_as_overpayment(client, order, stripe_on):
    from apps.billing.operations import payment_issues

    for session in ("cs_a", "cs_b"):  # deux sessions payées avant la fermeture de la première
        OnlinePayment.objects.create(session_id=session, order_id=order.id, amount=Decimal("100.00"))
    assert _webhook(client, completed("cs_a", 10000, event_id="evt_a")).content == b"processed"
    assert _webhook(client, completed("cs_b", 10000, event_id="evt_b")).content == b"processed"
    assert Payment.objects.count() == 2
    assert ("online_overpayment", 1) in [(code, count) for code, _, count in payment_issues()]
