"""Façade publique du module `inventory` (ARCHITECTURE §4.4)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from uuid import UUID

from apps.inventory.domain.states import AdjustmentReason, AllocationStatus
from apps.inventory.models import Allocation, StockCount, StockItem, StockMovement
from apps.inventory.services.ledger import StockUnavailable
from apps.inventory.services.stock import (
    adjust_stock,
    cancel_count,
    correct_movement,
    issue,
    open_count,
    receive,
    record_counts,
    release_allocation,
    set_minimum,
    validate_count,
)
from apps.inventory.services.stock import (
    allocate as _allocate,
)
from apps.inventory.services.stock import (
    consume as _consume,
)
from apps.inventory.services.stock import (
    release as _release,
)

DISPLAY_THRESHOLD = 3  # en dessous : « Plus que N » (SPEC §9.5)


@dataclass(frozen=True, slots=True)
class Availability:
    product_id: UUID
    tracking: str
    on_hand: int
    allocated: int
    minimum_quantity: int = 0
    average_cost: Decimal = Decimal("0")
    sold: bool = False

    @property
    def available(self) -> int:
        return self.on_hand - self.allocated

    @property
    def public_label(self) -> str:
        """Pièces en vrac : « En stock », « Plus que N », « Sur demande » (§9.5)."""
        if self.available <= 0:
            return "Sur demande"
        if self.tracking == "BULK" and self.available < DISPLAY_THRESHOLD:
            return f"Plus que {self.available}"
        return "En stock"


@dataclass(frozen=True, slots=True)
class AllocationRef:
    id: UUID
    expires_at: datetime | None


@dataclass(frozen=True, slots=True)
class MovementView:
    id: UUID
    kind: str
    kind_label: str
    delta_on_hand: int
    delta_allocated: int
    unit_cost: Decimal | None
    average_cost_after: Decimal
    reason_label: str
    comment: str
    reference: str
    actor_email: str
    occurred_at: datetime
    corrected: bool


@dataclass(frozen=True, slots=True)
class AllocationView:
    id: UUID
    product_id: UUID
    quantity: int
    holder: str
    status: str
    status_label: str
    expires_at: datetime | None
    created_at: datetime


def availability_for(product_ids) -> dict[UUID, Availability]:
    ids = list(product_ids)
    sold = set(
        StockMovement.objects.filter(stock_item__product_id__in=ids, kind="SALE").values_list(
            "stock_item__product_id", flat=True
        )
    )
    out = {}
    for item in StockItem.objects.filter(product_id__in=ids):
        out[item.product_id] = Availability(
            product_id=item.product_id,
            tracking=item.tracking,
            on_hand=item.on_hand,
            allocated=item.allocated,
            minimum_quantity=item.minimum_quantity,
            average_cost=item.average_cost,
            sold=item.product_id in sold,
        )
    return out


def available_product_ids(product_ids=None) -> list[UUID]:
    from django.db.models import F

    qs = StockItem.objects.filter(on_hand__gt=F("allocated"))
    if product_ids is not None:
        qs = qs.filter(product_id__in=list(product_ids))
    return list(qs.values_list("product_id", flat=True))


def has_active_allocation(product_id: UUID) -> bool:
    return Allocation.objects.filter(
        stock_item__product_id=product_id, status=AllocationStatus.ACTIVE
    ).exists()


def archive_problems(product_id: UUID) -> list[str]:
    """§7.1 : archivage possible sans allocation active et avec un stock physique nul (ou véhicule vendu)."""
    item = StockItem.objects.filter(product_id=product_id).first()
    if item is None:
        return []
    problems = []
    if has_active_allocation(product_id):
        problems.append("Une allocation est active.")
    if item.on_hand > 0:
        problems.append("Le stock physique n'est pas nul.")
    return problems


def movements(product_id: UUID, limit: int = 100) -> list[MovementView]:
    qs = (
        StockMovement.objects.filter(stock_item__product_id=product_id)
        .select_related("actor")
        .prefetch_related("corrections")[:limit]
    )
    return [
        MovementView(
            id=m.pk,
            kind=m.kind,
            kind_label=m.get_kind_display(),
            delta_on_hand=m.delta_on_hand,
            delta_allocated=m.delta_allocated,
            unit_cost=m.unit_cost,
            average_cost_after=m.average_cost_after,
            reason_label=m.get_reason_display() if m.reason else "",
            comment=m.comment,
            reference=m.reference,
            actor_email=m.actor.email if m.actor_id else "Système",
            occurred_at=m.occurred_at,
            corrected=bool(m.corrections.all()),
        )
        for m in qs
    ]


def allocations(product_id: UUID | None = None, *, active_only: bool = True) -> list[AllocationView]:
    qs = Allocation.objects.select_related("stock_item").order_by("-created_at")
    if product_id:
        qs = qs.filter(stock_item__product_id=product_id)
    if active_only:
        qs = qs.filter(status=AllocationStatus.ACTIVE)
    return [
        AllocationView(
            id=a.pk,
            product_id=a.stock_item.product_id,
            quantity=a.quantity,
            holder=a.holder,
            status=a.status,
            status_label=a.get_status_display(),
            expires_at=a.expires_at,
            created_at=a.created_at,
        )
        for a in qs[:200]
    ]


def allocate(
    ctx, *, product_id: UUID, quantity: int, holder: str, expires_at: datetime | None
) -> AllocationRef:
    a = _allocate(ctx, product_id=product_id, quantity=quantity, holder=holder, expires_at=expires_at)
    return AllocationRef(id=a.pk, expires_at=a.expires_at)


def release(ctx, *, allocation_id: UUID, reason: str) -> None:
    _release(ctx, allocation_id=allocation_id, reason=reason)


def consume(
    ctx, *, allocation_id: UUID, reference: str = "", quantity: int | None = None, idempotency_key: str = ""
) -> tuple[UUID, Decimal | None]:
    """Renvoie (mouvement, coût unitaire figé à la sortie). `quantity` : remise partielle."""
    m = _consume(
        ctx,
        allocation_id=allocation_id,
        reference=reference,
        quantity=quantity,
        idempotency_key=idempotency_key,
    )
    return m.pk, m.unit_cost


def allocation_states(allocation_ids) -> dict[UUID, tuple[str, int, datetime | None]]:
    """(statut, quantité restante, échéance) par allocation."""
    return {
        a.pk: (a.status, a.quantity, a.expires_at)
        for a in Allocation.objects.filter(pk__in=[i for i in allocation_ids if i])
    }


def receive_return(
    ctx, *, product_id: UUID, quantity: int, unit_cost: Decimal | None, reference: str, idempotency_key: str
) -> UUID:
    """Retour client remis en vente (SAL-15) : entrée au coût de la sortie d'origine."""
    tracking = availability_for([product_id]).get(product_id)
    m = receive(
        ctx,
        product_id=product_id,
        tracking=tracking.tracking if tracking else "BULK",
        quantity=quantity,
        unit_cost=unit_cost if unit_cost is not None else Decimal("0"),
        reference=reference,
        idempotency_key=idempotency_key,
        kind="CUSTOMER_RETURN",
    )
    return m.pk


def low_stock(limit: int = 100) -> list[Availability]:
    from django.db.models import F

    qs = StockItem.objects.filter(
        tracking="BULK", minimum_quantity__gt=0, on_hand__lte=F("allocated") + F("minimum_quantity")
    )[:limit]
    return [
        Availability(
            product_id=i.product_id,
            tracking=i.tracking,
            on_hand=i.on_hand,
            allocated=i.allocated,
            minimum_quantity=i.minimum_quantity,
            average_cost=i.average_cost,
        )
        for i in qs
    ]


def low_stock_count() -> int:
    """Articles en vrac dont le disponible est au plus le seuil minimal (seuil renseigné)."""
    from django.db.models import F

    return StockItem.objects.filter(
        tracking="BULK", minimum_quantity__gt=0, on_hand__lte=F("allocated") + F("minimum_quantity")
    ).count()


def stock_value() -> Decimal:
    """Σ on_hand × PMP (vrac) + coût spécifique des articles sériels (SPEC §9.6)."""
    from django.db.models import DecimalField, ExpressionWrapper, F, Sum

    total = StockItem.objects.aggregate(
        v=Sum(
            ExpressionWrapper(
                F("on_hand") * F("average_cost"), output_field=DecimalField(max_digits=18, decimal_places=4)
            )
        )
    )["v"]
    return (total or Decimal("0")).quantize(Decimal("0.01"))


def counts(limit: int = 50) -> list[StockCount]:
    return list(StockCount.objects.order_by("-created_at")[:limit])


def get_count(count_id: UUID) -> StockCount:
    return StockCount.objects.prefetch_related("lines__stock_item").get(pk=count_id)


__all__ = [
    "AdjustmentReason",
    "AllocationRef",
    "AllocationView",
    "Availability",
    "MovementView",
    "StockUnavailable",
    "adjust_stock",
    "allocate",
    "allocations",
    "archive_problems",
    "availability_for",
    "available_product_ids",
    "cancel_count",
    "consume",
    "correct_movement",
    "counts",
    "get_count",
    "has_active_allocation",
    "issue",
    "low_stock",
    "low_stock_count",
    "movements",
    "open_count",
    "receive",
    "record_counts",
    "release",
    "release_allocation",
    "set_minimum",
    "stock_value",
    "validate_count",
]
