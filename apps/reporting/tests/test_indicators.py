"""Lot 5 (SPEC §5.18, §9.6, §14.2) : indicateurs rapprochés des factures et des règlements,
périodes et comparaison, instantanés quotidiens, exports CSV, permissions financières."""

from datetime import date, timedelta
from decimal import Decimal

import pytest
from django.conf import settings
from django.db.models import Sum
from django.urls import reverse

from apps.account.tests.test_online_sales import published_part
from apps.billing import api as billing
from apps.billing.models import Invoice, InvoiceLine, Payment, Refund
from apps.billing.tests.fixtures import (
    configure_billing,
    confirmed_order,
    deliver_all,
    person,
    reference,
    stocked_vehicle,
)
from apps.core import time
from apps.reporting import api as reporting
from apps.reporting.models import KpiSnapshot
from apps.sales import api as sales
from conftest import make_staff

pytestmark = pytest.mark.django_db

ROLES = [
    "SUPER_ADMIN",
    "DIRECTION",
    "RESPONSABLE_COMMERCIAL",
    "COMMERCIAL",
    "GESTIONNAIRE_STOCK",
    "GESTIONNAIRE_CATALOGUE",
    "COMPTABILITE",
    "PREPARATEUR",
]
FINANCIAL_ROLES = {"SUPER_ADMIN", "DIRECTION", "RESPONSABLE_COMMERCIAL", "COMPTABILITE"}


@pytest.fixture
def boss_user():
    return make_staff("dir@example.test", "DIRECTION")


@pytest.fixture
def boss(boss_user, ctx_for):
    return ctx_for(boss_user)


@pytest.fixture
def world(boss):
    ref = reference(boss)
    configure_billing(boss)
    return {
        "ref": ref,
        "part": published_part(boss, ref, quantity=5),
        "vehicle": stocked_vehicle(boss, ref),
        "customer": person(boss),
    }


def _values(financials=True, name="mois"):
    current, previous = reporting.preset(name, time.business_date())
    return {m.metric.key: m for m in reporting.dashboard(current, previous, financials=financials)}


def test_indicators_reconcile_with_invoices_and_payments(boss, world):
    """Critère du lot 5 : CA commandé, facturé, encaissé et marge rapprochés des pièces comptables."""
    part = world["part"]
    order = confirmed_order(boss, world["customer"], [(part.product_id, 2)])
    pay = billing.record_payment(
        boss, order_id=order.id, amount=Decimal("100"), method="CARD", idempotency_key="p1"
    )
    deliver_all(boss, order.id)  # remise après paiement complet
    invoice = billing.issue_invoice(boss, invoice_id=billing.prepare_invoice(boss, order_id=order.id).pk)
    billing.refund_payment(
        boss, payment_id=pay.pk, amount=Decimal("30"), method="CARD", reason="Geste", idempotency_key="r1"
    )
    # Commande confirmée puis annulée dans la période : neutre sur le CA commandé.
    cancelled = confirmed_order(boss, world["customer"], [(part.product_id, 1)])
    sales.cancel_order(boss, order_id=cancelled.id, reason="Client injoignable")

    v = _values()
    issued = Invoice.objects.filter(status="ISSUED", kind="INVOICE").aggregate(
        net=Sum("total") - Sum("tax_total")
    )["net"]
    assert v["invoiced_revenue"].value == issued == Decimal("100.00")
    assert v["ordered_revenue"].value == order.total - order.tax_total
    cash = (Payment.objects.aggregate(s=Sum("amount"))["s"] or 0) - (
        Refund.objects.aggregate(s=Sum("amount"))["s"] or 0
    )
    assert v["cash_in"].value == cash == Decimal("70.00")
    assert v["gross_margin"].value == Decimal("100.00") - 2 * Decimal("20.00")
    assert v["margin_rate"].value == Decimal("60.00")
    assert v["outstanding_payments"].value == order.total - billing.net_paid(order.id) == Decimal("30.00")
    assert v["sales_part"].value == 1 and v["sales_vehicle"].value == 0
    assert invoice.number.startswith("FA-")

    # Avoir : le CA facturé et la marge baissent du même montant que l'avoir.
    line = InvoiceLine.objects.get(invoice_id=invoice.pk)
    credit = billing.prepare_credit_note(
        boss, invoice_id=invoice.pk, reason="Retour", quantities={line.pk: 1}
    )
    billing.issue_invoice(boss, invoice_id=credit.pk)
    v = _values()
    assert v["invoiced_revenue"].value == Decimal("50.00")
    assert v["gross_margin"].value == Decimal("30.00")


def test_stock_and_commercial_counts(boss, world):
    v = _values(financials=False)
    assert v["vehicles_available"].value == 1 and v["vehicles_reserved"].value == 0
    assert v["parts_available"].value == 1 and v["parts_out_of_stock"].value == 0
    assert "stock_value" not in v and "invoiced_revenue" not in v  # RPT-06

    confirmed_order(
        boss, world["customer"], [(world["vehicle"].product_id, 1), (world["part"].product_id, 5)]
    )
    v = _values()
    assert v["vehicles_available"].value == 0 and v["vehicles_reserved"].value == 1
    assert v["parts_available"].value == 0 and v["parts_out_of_stock"].value == 1
    assert v["open_orders"].value == 1
    assert v["stock_value"].value == Decimal("21000.00") + 5 * Decimal("20.00")


def test_vehicle_sale_duration_is_median_from_ready_to_handover(boss, world):
    from apps.vehicles.models import Vehicle

    vehicle = world["vehicle"]
    Vehicle.objects.filter(pk=vehicle.pk).update(ready_at=time.now() - timedelta(days=12))
    order = confirmed_order(boss, world["customer"], [(vehicle.product_id, 1)])
    billing.record_payment(
        boss, order_id=order.id, amount=order.total, method="TRANSFER", idempotency_key="v1"
    )
    deliver_all(boss, order.id)
    v = _values(financials=False)
    assert Decimal("11.9") <= v["vehicle_sale_days"].value <= Decimal("12.1")


def test_periods_and_previous_period():
    current, previous = reporting.preset("mois", date(2027, 3, 31))
    assert (current.start, current.end) == (date(2027, 3, 1), date(2027, 3, 31))
    assert (previous.start, previous.end) == (date(2027, 2, 1), date(2027, 2, 28))
    current, previous = reporting.preset("semaine", date(2027, 1, 6))  # mercredi
    assert current.start == date(2027, 1, 4) and previous == reporting.Period(
        date(2026, 12, 28), date(2026, 12, 30)
    )
    current, previous = reporting.custom(date(2027, 1, 10), date(2027, 1, 19))
    assert previous == reporting.Period(date(2026, 12, 31), date(2027, 1, 9))
    since, until = reporting.Period(date(2027, 1, 1), date(2027, 1, 1)).bounds()
    assert since.utcoffset() == timedelta(hours=-3) and (until - since) == timedelta(days=1)


def test_daily_snapshot_is_idempotent_and_feeds_the_comparison(boss, world):
    today = time.business_date()
    yesterday = today - timedelta(days=1)
    written = reporting.take_snapshot(yesterday)
    assert written == KpiSnapshot.objects.filter(date=yesterday).count() > 0
    assert reporting.take_snapshot(yesterday) == written
    assert KpiSnapshot.objects.filter(date=yesterday).count() == written
    assert KpiSnapshot.objects.get(date=yesterday, metric="vehicles_available").value == 1

    confirmed_order(boss, world["customer"], [(world["vehicle"].product_id, 1)])
    v = _values(name="jour")
    assert v["vehicles_available"].value == 0 and v["vehicles_available"].previous == 1
    assert v["vehicles_available"].change == Decimal("-100.0") and v["vehicles_available"].trend == "down"
    assert reporting.history(["vehicles_available"], yesterday, today)[0][0] == yesterday
    assert ("apps.reporting.tasks.daily_snapshot", "00:20") in settings.PERIODIC_TASKS


def test_snapshot_task_runs(boss, world):
    from apps.reporting.tasks import daily_snapshot

    assert daily_snapshot.call() > 0
    assert KpiSnapshot.objects.filter(date=time.business_date() - timedelta(days=1)).exists()


@pytest.mark.parametrize("role", ROLES)
def test_screen_hides_financials_without_permission(client, world, role):
    """RPT-06 : sans `reporting.view_financials`, ni carte ni colonne CSV financière."""
    client.force_login(make_staff("role@example.test", role))
    url = reverse("backoffice:indicators")
    response = client.get(url)
    assert response.status_code == 200
    html = response.content.decode()
    financial = role in FINANCIAL_ROLES
    assert ("CA facturé HT" in html) == financial
    assert "Véhicules disponibles" in html
    export = client.get(url, {"periode": "annee", "export": "tableau"})
    assert export["Content-Type"].startswith("text/csv")
    body = export.content.decode("utf-8")
    assert body.startswith("﻿Indicateur;")
    assert ("Marge brute" in body) == financial
    history = client.get(url, {"export": "historique"}).content.decode("utf-8")
    assert ("Valeur du stock" in history) == financial


def test_screen_custom_period_and_access(client, world):
    url = reverse("backoffice:indicators")
    client.force_login(make_staff("cpt@example.test", "COMPTABILITE"))
    ok = client.get(url, {"periode": "perso", "debut": "2026-01-01", "fin": "2026-01-31"})
    assert ok.status_code == 200 and "du 01/01/2026 au 31/01/2026" in ok.content.decode()
    bad = client.get(url, {"periode": "perso", "debut": "n'importe quoi"})
    assert bad.status_code == 400
    client.logout()
    client.force_login(make_staff("nomfa@example.test", "DIRECTION", mfa=False))
    assert client.get(url).status_code in (302, 403)


def test_customer_cannot_open_indicators(client, customer):
    client.force_login(customer)
    assert client.get(reverse("backoffice:indicators")).status_code in (302, 403, 404)


def test_indicators_page_query_count_does_not_grow_with_data(client, boss, boss_user, world):
    """SPEC §13.1 : nombre de requêtes constant, indépendant du volume de commandes."""
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    client.force_login(boss_user)
    url = reverse("backoffice:indicators")

    def count() -> int:
        with CaptureQueriesContext(connection) as ctx:
            assert client.get(url).status_code == 200
        return len(ctx.captured_queries)

    confirmed_order(boss, world["customer"], [(world["part"].product_id, 1)])
    first = count()
    for _ in range(3):
        confirmed_order(boss, world["customer"], [(world["part"].product_id, 1)])
    assert count() == first
