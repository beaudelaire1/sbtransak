"""Concurrence réelle (SPEC §13 lot 3) : transactions parallèles sur PostgreSQL.

- dernière pièce et véhicule unique : une seule confirmation réussit (BR-21, verrou de ligne de stock) ;
- numérotation des factures sans trou sous charge (BR-50) ;
- remboursements simultanés plafonnés (BIL-09, vérifié sous verrou).
"""

from __future__ import annotations

import threading
from decimal import Decimal

import pytest
from django.db import close_old_connections, connection

from apps.billing import api as billing
from apps.billing.models import Invoice, Refund
from apps.billing.tests.fixtures import (
    configure_billing,
    deliver_all,
    person,
    reference,
    stocked_part,
    stocked_vehicle,
)
from apps.core.errors import BusinessRuleViolation
from apps.sales import api as sales
from conftest import make_staff

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


def run_parallel(*calls):
    """Lance les appels en même temps (barrière), chacun dans sa connexion ; renvoie résultats ou erreurs."""
    barrier = threading.Barrier(len(calls))
    results: list = [None] * len(calls)

    def worker(i, fn):
        try:
            barrier.wait(timeout=10)
            results[i] = fn()
        except Exception as exc:  # noqa: BLE001 : l'erreur est le résultat attendu pour le perdant
            results[i] = exc
        finally:
            connection.close()

    threads = [threading.Thread(target=worker, args=(i, fn)) for i, fn in enumerate(calls)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=60)
    stuck = [i for i, t in enumerate(threads) if t.is_alive()]
    close_old_connections()
    assert not stuck, f"Appels toujours en cours après 60 s : {stuck} ; résultats : {results}"
    return results


@pytest.fixture
def boss(ctx_for):
    return ctx_for(make_staff("dir@example.test", "DIRECTION"))


def _draft_orders(boss, product_id, n):
    orders = []
    for i in range(n):
        customer = person(boss, last_name=f"Client{i}")
        order = sales.create_order(boss, customer_id=customer.pk)
        sales.set_order_line(boss, order_id=order.pk, product_id=product_id, quantity=1)
        orders.append(order.pk)
    return orders


def test_last_part_is_sold_once(boss):
    ref = reference(boss)
    part = stocked_part(boss, ref, quantity=1)
    orders = _draft_orders(boss, part.product_id, 4)
    results = run_parallel(*[(lambda oid=oid: sales.confirm_order(boss, order_id=oid)) for oid in orders])
    wins = [r for r in results if not isinstance(r, Exception)]
    losses = [r for r in results if isinstance(r, BusinessRuleViolation)]
    assert len(wins) == 1 and len(losses) == 3, results


def test_vehicle_is_sold_once(boss):
    ref = reference(boss)
    vehicle = stocked_vehicle(boss, ref)
    orders = _draft_orders(boss, vehicle.product_id, 3)
    results = run_parallel(*[(lambda oid=oid: sales.confirm_order(boss, order_id=oid)) for oid in orders])
    assert sum(not isinstance(r, Exception) for r in results) == 1, results
    assert sum(isinstance(r, BusinessRuleViolation) for r in results) == 2, results


def test_invoice_numbers_have_no_gap_under_load(boss):
    ref = reference(boss)
    configure_billing(boss)
    part = stocked_part(boss, ref, quantity=6)
    drafts = []
    for i in range(6):
        customer = person(boss, last_name=f"Num{i}")
        order = sales.create_order(boss, customer_id=customer.pk)
        sales.set_order_line(boss, order_id=order.pk, product_id=part.product_id, quantity=1)
        sales.confirm_order(boss, order_id=order.pk)
        deliver_all(boss, order.pk)
        drafts.append(billing.prepare_invoice(boss, order_id=order.pk).pk)
    results = run_parallel(*[(lambda d=d: billing.issue_invoice(boss, invoice_id=d)) for d in drafts])
    assert not [r for r in results if isinstance(r, Exception)], results
    numbers = sorted(Invoice.objects.filter(kind="INVOICE").values_list("number", flat=True))
    year = numbers[0].split("-")[1]
    assert numbers == [f"FA-{year}-{n:05d}" for n in range(1, 7)], (numbers, results)


def test_parallel_refunds_cannot_exceed_payment(boss):
    ref = reference(boss)
    configure_billing(boss)
    part = stocked_part(boss, ref, quantity=2)
    customer = person(boss)
    order = sales.create_order(boss, customer_id=customer.pk)
    sales.set_order_line(boss, order_id=order.pk, product_id=part.product_id, quantity=2)
    sales.confirm_order(boss, order_id=order.pk)
    pay = billing.record_payment(
        boss, order_id=order.pk, amount=Decimal("100"), method="CARD", idempotency_key="p"
    )
    results = run_parallel(
        *[
            (
                lambda i=i: billing.refund_payment(
                    boss,
                    payment_id=pay.pk,
                    amount=Decimal("60"),
                    method="CARD",
                    reason="R",
                    idempotency_key=f"r{i}",
                )
            )
            for i in range(3)
        ]
    )
    assert sum(not isinstance(r, Exception) for r in results) == 1, results
    assert sum(r.amount for r in Refund.objects.all()) == Decimal("60.00")
