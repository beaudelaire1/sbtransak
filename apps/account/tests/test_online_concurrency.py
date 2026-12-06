"""Lot 4 : deux clients valident en même temps la dernière pièce en ligne ; une seule commande passe."""

from __future__ import annotations

from decimal import Decimal

import pytest

from apps.account.tests.test_online_sales import published_part
from apps.billing.tests.fixtures import configure_billing, reference
from apps.billing.tests.test_concurrency import run_parallel
from apps.catalog import api as catalog
from apps.content import api as content
from apps.core.errors import BusinessRuleViolation
from apps.core.usecase import UseCaseContext
from apps.inventory import api as inventory
from apps.parties import api as parties
from apps.sales import api as sales
from apps.sales.models import Order
from conftest import make_staff, make_user

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


def test_last_part_online_only_one_order_wins(ctx_for):
    boss = ctx_for(make_staff("dir@example.test", "DIRECTION"))
    ref = reference(boss)
    configure_billing(boss)
    part = published_part(boss, ref, quantity=1)
    content.save_legal_draft(boss, kind="CGV", body="CGV")
    content.publish_legal_draft(boss, kind="CGV")
    cgv = content.current_legal_version_id("CGV")
    ctxs = []
    for email in ("a@example.test", "b@example.test"):
        ctx = UseCaseContext(actor=make_user(email, last_name="Client"), ip="127.0.0.1")
        party_id = parties.attach_web_account(ctx, email_verified=True)
        sales.add_to_cart(session_key=None, customer_id=party_id, product_id=part.product_id, quantity=1)
        ctxs.append(ctx)

    def submit(ctx, key):
        return lambda: sales.submit_online_order(
            ctx, cgv_version_id=cgv, idempotency_key=key, expected_total=Decimal("50.00")
        )

    results = run_parallel(submit(ctxs[0], "a"), submit(ctxs[1], "b"))
    winners = [r for r in results if isinstance(r, Order)]
    losers = [r for r in results if isinstance(r, BusinessRuleViolation)]
    assert len(winners) == 1 and len(losers) == 1, results
    assert Order.objects.filter(status="SUBMITTED").count() == 1
    a = inventory.availability_for([part.product_id])[part.product_id]
    assert (a.on_hand, a.allocated) == (1, 1)
    assert catalog.get_product(part.product_id).is_public
