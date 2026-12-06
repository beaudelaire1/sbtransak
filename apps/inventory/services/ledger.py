"""Grand livre de stock (ARCHITECTURE §5.7, STK-01 à STK-09, BR-20 à BR-24).

`post_movement()` est le seul chemin d'écriture du stock : il verrouille l'article, écrit le
mouvement (ajout seul) et met à jour la projection dans la même transaction. Les contraintes en
base (`on_hand >= 0`, `0 <= allocated <= on_hand`, sériel ≤ 1) refusent tout état incohérent.
"""

from __future__ import annotations

from decimal import Decimal
from uuid import UUID

from django.db import IntegrityError, connection, transaction

from apps.core import time
from apps.core.errors import BusinessRuleViolation
from apps.inventory.domain.costing import weighted_average
from apps.inventory.models import StockItem, StockMovement


class StockUnavailable(BusinessRuleViolation):
    def __init__(self, available: int) -> None:
        super().__init__("stock_unavailable", f"Quantité indisponible : {max(available, 0)} disponible(s).")
        self.available = available


def ensure_item(product_id: UUID, tracking: str) -> StockItem:
    item, _ = StockItem.objects.get_or_create(product_id=product_id, defaults={"tracking": tracking})
    return item


def lock_item(product_id: UUID) -> StockItem:
    return StockItem.objects.select_for_update().get(product_id=product_id)


def post_movement(
    item: StockItem,
    *,
    kind: str,
    idempotency_key: str,
    delta_on_hand: int = 0,
    delta_allocated: int = 0,
    unit_cost: Decimal | None = None,
    reason: str = "",
    comment: str = "",
    reference: str = "",
    corrects: StockMovement | None = None,
    actor=None,
) -> StockMovement:
    """Écrit un mouvement sur un article verrouillé (`lock_item`). Idempotent par clé."""
    if not connection.in_atomic_block:
        raise RuntimeError("post_movement() doit être appelé dans une transaction ouverte.")
    existing = StockMovement.objects.filter(idempotency_key=idempotency_key).first()
    if existing is not None:
        return existing
    new_on_hand = item.on_hand + delta_on_hand
    new_allocated = item.allocated + delta_allocated
    if new_on_hand < 0 or (delta_allocated > 0 and new_allocated > new_on_hand):
        raise StockUnavailable(item.on_hand - item.allocated)
    if new_on_hand < new_allocated:
        raise BusinessRuleViolation("stock_allocated", "Ce stock est alloué : libérez d'abord l'allocation.")
    if item.tracking == StockItem.Tracking.SERIAL and new_on_hand > 1:
        raise BusinessRuleViolation("serial_one", "Un article sériel ne compte qu'une unité.")
    avg = item.average_cost
    if (
        delta_on_hand > 0
        and unit_cost is not None
        and kind in ("PURCHASE_RECEIPT", "ADJUSTMENT", "CUSTOMER_RETURN")
    ):
        if item.tracking == StockItem.Tracking.SERIAL:
            avg = unit_cost  # coût spécifique (STK-08)
        else:
            avg = weighted_average(item.on_hand, item.average_cost, delta_on_hand, unit_cost)
    out_cost = unit_cost if unit_cost is not None else (item.average_cost if delta_on_hand < 0 else None)
    try:
        with transaction.atomic():
            movement = StockMovement.objects.create(
                stock_item=item,
                kind=kind,
                delta_on_hand=delta_on_hand,
                delta_allocated=delta_allocated,
                unit_cost=out_cost,  # STK-09 : chaque sortie enregistre son coût unitaire
                average_cost_after=avg,
                reason=reason,
                comment=comment[:300],
                reference=reference[:80],
                corrects=corrects,
                idempotency_key=idempotency_key,
                actor=actor if actor is not None and getattr(actor, "is_authenticated", False) else None,
                occurred_at=time.now(),
            )
            StockItem.objects.filter(pk=item.pk).update(
                on_hand=new_on_hand, allocated=new_allocated, average_cost=avg
            )
    except IntegrityError as exc:
        raise StockUnavailable(item.on_hand - item.allocated) from exc
    item.on_hand, item.allocated, item.average_cost = new_on_hand, new_allocated, avg
    return movement
