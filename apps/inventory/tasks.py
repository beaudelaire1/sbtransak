"""Tâches du module `inventory` (ARCHITECTURE §5.13)."""

from __future__ import annotations

import logging

from django.db.models import F, Sum
from django.tasks import task

logger = logging.getLogger(__name__)


@task
def expire_allocations() -> int:
    """Libère les allocations échues (STK-04). Toutes les 5 minutes."""
    from apps.core import time
    from apps.core.usecase import UseCaseContext, use_case
    from apps.inventory.events import AllocationExpired
    from apps.inventory.models import Allocation
    from apps.inventory.services.ledger import lock_item
    from apps.inventory.services.stock import _close

    @use_case(public=True, audit="inventory.allocation.expire")
    def _expire(ctx: UseCaseContext, allocation_id) -> bool:
        alloc = Allocation.objects.select_for_update().get(pk=allocation_id)
        if alloc.status != "ACTIVE" or alloc.expires_at is None or alloc.expires_at > time.now():
            return False
        item = lock_item(alloc.stock_item.product_id)
        _close(alloc, item, "EXPIRED", "Échéance dépassée", ctx)
        ctx.emit(AllocationExpired(allocation_id=alloc.pk, product_id=item.product_id, holder=alloc.holder))
        ctx.audit(alloc, holder=alloc.holder)
        return True

    due = Allocation.objects.filter(status="ACTIVE", expires_at__lte=time.now()).values_list("pk", flat=True)
    return sum(1 for pk in list(due) if _expire(UseCaseContext.system(), pk))


@task
def stock_low_digest() -> int:
    """Récapitulatif quotidien des articles en vrac sous le seuil (STK-07)."""
    from apps.core import time
    from apps.core.models import OutboxEvent
    from apps.inventory.models import StockItem

    low = list(
        StockItem.objects.filter(
            tracking="BULK", minimum_quantity__gt=0, on_hand__lte=F("allocated") + F("minimum_quantity")
        ).values_list("product_id", flat=True)
    )
    if not low:
        return 0
    day = time.business_date().isoformat()
    if not OutboxEvent.objects.filter(name="inventory.stock_low.v1", payload__day=day).exists():
        now = time.now()
        OutboxEvent.objects.create(
            name="inventory.stock_low.v1",
            occurred_at=now,
            available_at=now,
            payload={"day": day, "product_ids": [str(p) for p in low]},
        )
    return len(low)


@task
def reconcile_ledger() -> int:
    """Rapprochement nocturne : projection = somme du grand livre. Un écart est une alerte (§8.5)."""
    from apps.inventory.models import StockItem, StockMovement

    sums = {
        r["stock_item_id"]: (r["on_hand"] or 0, r["allocated"] or 0)
        for r in StockMovement.objects.values("stock_item_id").annotate(
            on_hand=Sum("delta_on_hand"), allocated=Sum("delta_allocated")
        )
    }
    gaps = 0
    for item in StockItem.objects.all().only("pk", "on_hand", "allocated"):
        expected = sums.get(item.pk, (0, 0))
        if (item.on_hand, item.allocated) != expected:
            gaps += 1
            logger.error(
                "Écart de stock %s : projection %s/%s, grand livre %s/%s",
                item.pk,
                item.on_hand,
                item.allocated,
                *expected,
            )
    if gaps:
        from apps.core import time
        from apps.core.models import OutboxEvent

        now = time.now()
        bucket = now.strftime("%Y-%m-%dT%H")
        if not OutboxEvent.objects.filter(
            name="core.ops_alert.v1", payload__bucket=bucket, payload__signature="ledger_gap"
        ).exists():
            OutboxEvent.objects.create(
                name="core.ops_alert.v1",
                occurred_at=now,
                available_at=now,
                payload={
                    "bucket": bucket,
                    "signature": "ledger_gap",
                    "issues": [
                        {
                            "code": "ledger_gap",
                            "label": "Écarts entre le grand livre et le stock",
                            "count": gaps,
                        }
                    ],
                },
            )
    return gaps
