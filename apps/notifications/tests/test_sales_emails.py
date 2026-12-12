"""E-mails clients du lot 3 (SPEC §12) : devis, confirmation, prête, facture, règlement, annulation."""

from decimal import Decimal

import pytest
from django.core import mail

from apps.billing import api as billing
from apps.billing.tests.fixtures import configure_billing, deliver_all, person, reference, stocked_part
from apps.core.events import dispatch_pending
from apps.notifications.models import EmailMessage, Notification
from apps.notifications.services.send_email import send_email
from apps.sales import api as sales
from conftest import make_staff

pytestmark = pytest.mark.django_db


@pytest.fixture
def boss(ctx_for):
    return ctx_for(make_staff("dir@example.test", "DIRECTION"))


def _send_all():
    dispatch_pending()
    for msg in EmailMessage.objects.exclude(status="SENT"):
        assert send_email(str(msg.pk)) == "SENT", msg.error


def test_full_sale_sends_branded_emails_with_pdfs(boss, settings):
    settings.SITE_URL = "https://sbtransak.test"
    ref = reference(boss)
    configure_billing(boss)
    part = stocked_part(boss, ref, quantity=3)
    customer = person(boss)

    quote = sales.create_quote(boss, customer_id=customer.pk)
    sales.set_quote_line(boss, quote_id=quote.pk, product_id=part.product_id, quantity=2)
    sales.send_quote(boss, quote_id=quote.pk)
    sales.record_acceptance(boss, quote_id=quote.pk, note="Accord en agence")
    order = sales.convert_quote(boss, quote_id=quote.pk)
    f = sales.plan_fulfillment(boss, order_id=order.pk, quantities={sales.order(order.pk).lines[0].id: 2})
    sales.mark_ready(boss, fulfillment_id=f.pk)
    billing.record_payment(
        boss, order_id=order.pk, amount=Decimal("100"), method="CARD", idempotency_key="m1"
    )
    sales.hand_over(boss, fulfillment_id=f.pk, recipient_name="Léa Martin")  # après paiement complet
    invoice = billing.issue_invoice(boss, invoice_id=billing.prepare_invoice(boss, order_id=order.pk).pk)
    _send_all()

    by_template = {m.template: m for m in EmailMessage.objects.all()}
    assert {
        "quote_sent",
        "order_confirmed",
        "fulfillment_ready",
        "invoice_issued",
        "payment_received",
    } <= set(by_template)
    subjects = {m.subject: m for m in mail.outbox}
    quote_mail = subjects[f"Votre devis {quote.number}"]
    assert quote_mail.attachments[0][0] == f"Devis-{quote.number}.pdf"
    assert quote_mail.attachments[0][1][:4] == b"%PDF"
    invoice_mail = subjects[f"Facture {invoice.number}"]
    assert invoice_mail.attachments[0][0] == f"{invoice.number}.pdf"
    html = invoice_mail.alternatives[0][0]
    assert "#D6A53A" in html and invoice.number in html
    assert any("Règlement reçu" in s for s in subjects)
    assert Notification.objects.filter(kind="sales.quote_accepted").exists()


def test_cancelled_confirmed_order_is_announced(boss):
    ref = reference(boss)
    configure_billing(boss)
    part = stocked_part(boss, ref)
    customer = person(boss)
    order = sales.create_order(boss, customer_id=customer.pk)
    sales.set_order_line(boss, order_id=order.pk, product_id=part.product_id, quantity=1)
    draft = sales.create_order(boss, customer_id=customer.pk)
    sales.confirm_order(boss, order_id=order.pk)
    sales.cancel_order(boss, order_id=order.pk, reason="Rupture constructeur")
    sales.cancel_order(boss, order_id=draft.pk, reason="Doublon")
    _send_all()
    cancelled = EmailMessage.objects.filter(template="order_cancelled")
    assert cancelled.count() == 1
    sent = next(m for m in mail.outbox if m.subject.endswith("annulée"))
    assert "Rupture constructeur" in sent.body


def test_customer_without_email_gets_nothing(boss):
    ref = reference(boss)
    configure_billing(boss)
    part = stocked_part(boss, ref)
    from apps.parties import api as parties

    walk_in = parties.save_customer(
        boss, kind="PERSON", first_name="Jo", last_name="Comptoir", phone="0694112233"
    )
    order = sales.create_order(boss, customer_id=walk_in.pk)
    sales.set_order_line(boss, order_id=order.pk, product_id=part.product_id, quantity=1)
    sales.confirm_order(boss, order_id=order.pk)
    deliver_all(boss, order.pk)
    dispatch_pending()
    assert not EmailMessage.objects.exists()
