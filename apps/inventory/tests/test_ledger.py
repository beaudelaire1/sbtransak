from datetime import timedelta
from decimal import Decimal

import pytest
from django.db import DatabaseError, transaction

from apps.catalog.tests.fixtures import reference
from apps.core import time
from apps.core.errors import BusinessRuleViolation
from apps.inventory import api as inventory
from apps.inventory.models import StockItem, StockMovement
from apps.inventory.tasks import expire_allocations, reconcile_ledger
from apps.parts import api as parts
from conftest import make_staff

pytestmark = pytest.mark.django_db


@pytest.fixture
def boss(ctx_for):
    return ctx_for(make_staff("boss@example.test", "DIRECTION"))


@pytest.fixture
def part(boss):
    ref = reference(boss)
    return parts.create_part(
        boss,
        title="Filtre à huile",
        category_id=ref["pleaf"].pk,
        data={"brand_id": ref["brand"].pk, "condition": "NEW"},
    )


def test_weighted_average_cost_and_out_cost(boss, part):
    pid = part.product_id
    inventory.adjust_stock(
        boss,
        product_id=pid,
        tracking="BULK",
        delta=10,
        reason="INITIAL",
        comment="Initial",
        unit_cost=Decimal("4"),
    )
    inventory.adjust_stock(
        boss,
        product_id=pid,
        tracking="BULK",
        delta=10,
        reason="INITIAL",
        comment="Initial",
        unit_cost=Decimal("6"),
    )
    item = StockItem.objects.get(product_id=pid)
    assert item.on_hand == 20 and item.average_cost == Decimal("5.0000")
    alloc = inventory.allocate(boss, product_id=pid, quantity=3, holder="t:1", expires_at=None)
    movement_id, cost = inventory.consume(boss, allocation_id=alloc.id)
    assert cost == Decimal("5.0000")
    assert inventory.availability_for([pid])[pid].available == 17


def test_stock_cannot_go_negative_or_be_overallocated(boss, part):
    pid = part.product_id
    inventory.adjust_stock(
        boss,
        product_id=pid,
        tracking="BULK",
        delta=2,
        reason="INITIAL",
        comment="Initial",
        unit_cost=Decimal("4"),
    )
    with pytest.raises(BusinessRuleViolation):
        inventory.adjust_stock(
            boss, product_id=pid, tracking="BULK", delta=-3, reason="LOSS", comment="Perte"
        )
    inventory.allocate(boss, product_id=pid, quantity=2, holder="t:1", expires_at=None)
    with pytest.raises(inventory.StockUnavailable):
        inventory.allocate(boss, product_id=pid, quantity=1, holder="t:2", expires_at=None)


def test_movements_are_append_only_and_corrected_by_link(boss, part):
    pid = part.product_id
    m = inventory.adjust_stock(
        boss,
        product_id=pid,
        tracking="BULK",
        delta=5,
        reason="ENTRY_ERROR",
        comment="Saisie",
        unit_cost=Decimal("3"),
    )
    with pytest.raises(DatabaseError), transaction.atomic():
        StockMovement.objects.filter(pk=m.pk).update(comment="modifié")
    inventory.correct_movement(boss, movement_id=m.pk, comment="Doublon")
    assert StockItem.objects.get(product_id=pid).on_hand == 0
    with pytest.raises(BusinessRuleViolation):
        inventory.correct_movement(boss, movement_id=m.pk, comment="Encore")


def test_serial_item_holds_one_unit(boss):
    ref = reference(boss)
    p = parts.create_part(
        boss,
        title="Boîte de vitesses",
        category_id=ref["pleaf"].pk,
        data={"condition": "USED"},
        unique_item=True,
    )
    inventory.adjust_stock(
        boss,
        product_id=p.product_id,
        tracking="SERIAL",
        delta=1,
        reason="INITIAL",
        comment="Initial",
        unit_cost=Decimal("800"),
    )
    with pytest.raises(BusinessRuleViolation):
        inventory.adjust_stock(
            boss,
            product_id=p.product_id,
            tracking="SERIAL",
            delta=1,
            reason="INITIAL",
            comment="x",
            unit_cost=Decimal("1"),
        )


def test_expired_allocations_are_released(boss, part):
    pid = part.product_id
    inventory.adjust_stock(
        boss,
        product_id=pid,
        tracking="BULK",
        delta=1,
        reason="INITIAL",
        comment="Initial",
        unit_cost=Decimal("4"),
    )
    inventory.allocate(
        boss, product_id=pid, quantity=1, holder="t:1", expires_at=time.now() - timedelta(minutes=1)
    )
    assert expire_allocations.call() == 1
    assert inventory.availability_for([pid])[pid].available == 1
    assert reconcile_ledger.call() == 0


def test_stock_count_generates_adjustments(boss, part):
    pid = part.product_id
    inventory.adjust_stock(
        boss,
        product_id=pid,
        tracking="BULK",
        delta=8,
        reason="INITIAL",
        comment="Initial",
        unit_cost=Decimal("4"),
    )
    count = inventory.open_count(boss, label="Freinage", product_ids=[pid], scope={"category": "freinage"})
    line = count.lines.get()
    inventory.record_counts(boss, count_id=count.pk, counted={line.pk: 6})
    inventory.validate_count(boss, count_id=count.pk, comment="Inventaire annuel")
    assert StockItem.objects.get(product_id=pid).on_hand == 6
