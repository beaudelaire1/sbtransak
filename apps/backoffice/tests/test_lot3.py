"""Gestion du lot 3 (SPEC §10.3) : écrans clients, devis, commandes, exécutions, retours, facturation."""

from decimal import Decimal

import pytest
from django.urls import reverse

from apps.billing import api as billing
from apps.billing.models import Invoice, Payment
from apps.billing.tests.fixtures import configure_billing, deliver_all, person, reference, stocked_part
from apps.catalog import api as catalog
from apps.parties.models import Party
from apps.sales import api as sales
from apps.sales.models import Quote
from conftest import make_staff

pytestmark = pytest.mark.django_db


@pytest.fixture
def boss_user():
    return make_staff("boss@example.test", "DIRECTION")


@pytest.fixture
def data(boss_user, ctx_for):
    boss = ctx_for(boss_user)
    ref = reference(boss)
    configure_billing(boss)
    part = stocked_part(boss, ref, quantity=5)
    customer = person(boss)
    return {"boss": boss, "part": part, "customer": customer}


def test_counter_sale_through_the_screens(client, boss_user, data):
    client.force_login(boss_user)
    customer, part = data["customer"], data["part"]

    # Devis : création depuis la fiche, ligne, envoi (PDF), acceptation, conversion.
    r = client.post(reverse("backoffice:customer_action", args=[customer.pk, "devis"]))
    quote = Quote.objects.get()
    assert r.status_code == 302 and r["Location"] == reverse("backoffice:quote", args=[quote.pk])
    sku = catalog.get_product(part.product_id).sku
    client.post(
        reverse("backoffice:quote_action", args=[quote.pk, "ligne"]),
        {"sku": sku, "quantity": 2, "discount_kind": "", "discount_value": "0"},
    )
    client.post(reverse("backoffice:quote_action", args=[quote.pk, "envoyer"]))
    client.post(reverse("backoffice:quote_action", args=[quote.pk, "accepter"]), {"note": "Accord en agence"})
    r = client.post(reverse("backoffice:quote_action", args=[quote.pk, "convertir"]))
    order = sales.orders(status="CONFIRMED")[0]
    assert r["Location"] == reverse("backoffice:order", args=[order.id])

    page = client.get(reverse("backoffice:order", args=[order.id]))
    assert page.status_code == 200 and "Encaisser un règlement" in page.content.decode()
    line = sales.order(order.id).lines[0]

    # Préparation, règlement, remise, facture, émission : le parcours reste sur la page de la commande.
    r = client.post(reverse("backoffice:order_action", args=[order.id, "preparer"]), {f"x-{line.id}": 2})
    fulfillment = sales.fulfillments(order_id=order.id)[0]
    assert r["Location"] == reverse("backoffice:order", args=[order.id])
    client.post(reverse("backoffice:fulfillment_action", args=[fulfillment.id, "prete"]))
    client.post(
        reverse("backoffice:order_action", args=[order.id, "reglement"]),
        {"amount": "100.00", "method": "CARD", "reference": "", "idempotency_key": "screen-1"},
    )
    client.post(
        reverse("backoffice:order_action", args=[order.id, "reglement"]),
        {"amount": "100.00", "method": "CARD", "reference": "", "idempotency_key": "screen-1"},
    )  # double clic
    client.post(
        reverse("backoffice:fulfillment_action", args=[fulfillment.id, "remettre"]),
        {"recipient_name": "Léa Martin"},
    )
    assert sales.fulfillment(fulfillment.id).status == "HANDED_OVER"
    r = client.post(reverse("backoffice:order_action", args=[order.id, "facturer"]), {f"i-{line.id}": 2})
    invoice = Invoice.objects.get()
    client.post(reverse("backoffice:invoice_action", args=[invoice.pk, "emettre"]))
    invoice.refresh_from_db()
    assert invoice.status == "ISSUED" and invoice.number.startswith("FA-")
    assert billing.invoice(invoice.pk).outstanding == 0
    assert Payment.objects.count() == 1
    assert sales.order(order.id).status == "COMPLETED"

    for url in [
        reverse("backoffice:dashboard"),
        reverse("backoffice:customers"),
        reverse("backoffice:customer", args=[customer.pk]),
        reverse("backoffice:quotes"),
        reverse("backoffice:quote", args=[quote.pk]),
        reverse("backoffice:orders") + "?statut=",
        reverse("backoffice:order", args=[order.id]),
        reverse("backoffice:fulfillments") + "?statut=",
        reverse("backoffice:fulfillment", args=[fulfillment.id]),
        reverse("backoffice:returns"),
        reverse("backoffice:invoices"),
        reverse("backoffice:invoice", args=[invoice.pk]),
        reverse("backoffice:payments"),
        reverse("backoffice:accounting_exports"),
    ]:
        assert client.get(url).status_code == 200, url

    csv = client.get(
        reverse("backoffice:accounting_exports"),
        {"start": invoice.issue_date.isoformat(), "end": invoice.issue_date.isoformat(), "journal": "ventes"},
    )
    assert csv["Content-Type"].startswith("text/csv") and invoice.number in csv.content.decode("utf-8-sig")


def test_ready_unpaid_order_asks_to_collect_payment_before_hand_over(client, boss_user, data):
    """BR-14 étendue : la prochaine étape d'une commande prête et non soldée est l'encaissement."""
    boss = data["boss"]
    order = sales.create_order(boss, customer_id=data["customer"].pk)
    sales.set_order_line(boss, order_id=order.pk, product_id=data["part"].product_id, quantity=1)
    sales.confirm_order(boss, order_id=order.pk)
    line = sales.order(order.pk).lines[0]
    f = sales.plan_fulfillment(boss, order_id=order.pk, quantities={line.id: 1})
    sales.mark_ready(boss, fulfillment_id=f.pk)
    client.force_login(boss_user)
    page = client.get(reverse("backoffice:order", args=[order.pk])).content.decode()
    assert "Encaisser avant la remise" in page and "Il reste 50,00\u00a0€ à encaisser" in page
    assert "Remettre sans paiement complet (dérogation)" in page  # direction : dérogation possible
    assert "Confirmer le retrait par le client" not in page
    detail = client.get(reverse("backoffice:fulfillment", args=[f.pk])).content.decode()
    assert "Commande non soldée : reste 50,00\u00a0€" in detail

    billing.record_payment(
        boss, order_id=order.pk, amount=Decimal("50"), method="CARD", idempotency_key="before-hand-over"
    )
    page = client.get(reverse("backoffice:order", args=[order.pk])).content.decode()
    assert "Encaisser avant la remise" not in page and "Dérogation" not in page
    assert "Confirmer le retrait par le client" in page or "Confirmer la livraison" in page


def test_customer_creation_and_identity_from_screens(client, boss_user, data):
    client.force_login(boss_user)
    r = client.post(
        reverse("backoffice:customer_create"),
        {
            "kind": "ORGANIZATION",
            "company_name": "Transports Kourou",
            "siret": "98765432109876",
            "fiscal_residence": "FR",
        },
    )
    party = Party.objects.get(company_name="Transports Kourou")
    assert r["Location"] == reverse("backoffice:customer", args=[party.pk])
    client.post(
        reverse("backoffice:customer_action", args=[party.pk, "justificatif"]),
        {"document_type": "PASSPORT", "document_number": "FR123456"},
    )
    page = client.get(reverse("backoffice:customer", args=[party.pk])).content.decode()
    assert "Passeport" in page and "FR123456" not in page  # chiffré, jamais affiché


@pytest.mark.parametrize(
    ("role", "url_name", "status"),
    [
        ("COMPTABILITE", "invoices", 200),
        ("COMPTABILITE", "accounting_exports", 200),
        ("COMMERCIAL", "quotes", 200),
        ("COMMERCIAL", "accounting_exports", 403),
        ("PREPARATEUR", "fulfillments", 200),
        ("PREPARATEUR", "invoices", 403),
        ("GESTIONNAIRE_STOCK", "orders", 200),
        ("GESTIONNAIRE_STOCK", "customers", 403),
        ("GESTIONNAIRE_CATALOGUE", "customers", 403),
    ],
)
def test_lot3_screen_permissions(client, data, role, url_name, status):
    client.force_login(make_staff(f"{role.lower()}@example.test", role))
    assert client.get(reverse(f"backoffice:{url_name}")).status_code == status


def test_unknown_objects_are_404(client, boss_user, data):
    import uuid

    client.force_login(boss_user)
    for name in ("customer", "order", "invoice", "fulfillment"):
        assert client.get(reverse(f"backoffice:{name}", args=[uuid.uuid4()])).status_code == 404


def test_payment_link_shown_when_online_payment_is_on(client, boss_user, data, settings):
    from apps.core import api as core

    settings.STRIPE_SECRET_KEY, settings.STRIPE_WEBHOOK_SECRET = "sk_test", "whsec"
    settings.STRIPE_PUBLISHABLE_KEY = "pk_test"  # les trois clés sont exigées
    gate = core.get_gate("D-04")
    core.decide_gate(data["boss"], code="D-04", decision="Stripe", expected_version=gate.version)
    customer = person(data["boss"], last_name="Lien")
    order = sales.create_order(data["boss"], customer_id=customer.pk)
    sales.set_order_line(data["boss"], order_id=order.pk, product_id=data["part"].product_id, quantity=1)
    sales.confirm_order(data["boss"], order_id=order.pk)
    client.force_login(boss_user)
    page = client.get(reverse("backoffice:order", args=[order.pk])).content.decode()
    assert "/paiement/" in page
    # Remise sur dérogation de la direction : le reste dû est payable en ligne.
    deliver_all(data["boss"], order.pk, override_reason="Paiement en ligne attendu")
    assert billing.order_finance(order.pk).balance == Decimal("50.00")
