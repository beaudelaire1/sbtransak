"""Cas d'usage du stock : ajustements, corrections, allocations, inventaires (STK-01 à STK-07)."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from uuid import UUID

from apps.core import time
from apps.core.errors import BusinessRuleViolation
from apps.core.models.base import uuid7
from apps.core.usecase import UseCaseContext, use_case
from apps.inventory.domain.states import AdjustmentReason, AllocationStatus, CountStatus
from apps.inventory.events import AllocationExpired
from apps.inventory.models import Allocation, StockCount, StockCountLine, StockItem, StockMovement
from apps.inventory.services.ledger import StockUnavailable, ensure_item, lock_item, post_movement


@use_case(permission="inventory.adjust_stock", audit="inventory.adjust")
def adjust_stock(
    ctx: UseCaseContext,
    *,
    product_id: UUID,
    tracking: str,
    delta: int,
    reason: str,
    comment: str,
    unit_cost: Decimal | None = None,
) -> StockMovement:
    """STK-05 : motif choisi dans la liste et commentaire obligatoires. Une entrée porte son coût."""
    if reason not in AdjustmentReason.values:
        raise BusinessRuleViolation("reason", "Choisissez un motif.", field="reason")
    if not comment.strip():
        raise BusinessRuleViolation("comment", "Le commentaire est obligatoire.", field="comment")
    if delta == 0:
        raise BusinessRuleViolation("delta", "La quantité ne peut pas être nulle.", field="delta")
    if delta > 0 and unit_cost is None:
        raise BusinessRuleViolation("unit_cost", "Indiquez le coût unitaire de l'entrée.", field="unit_cost")
    if unit_cost is not None and unit_cost < 0:
        raise BusinessRuleViolation("unit_cost", "Coût invalide.", field="unit_cost")
    ensure_item(product_id, tracking)
    item = lock_item(product_id)
    movement = post_movement(
        item,
        kind="ADJUSTMENT",
        idempotency_key=f"adjust:{uuid7()}",
        delta_on_hand=delta,
        unit_cost=unit_cost if delta > 0 else None,
        reason=reason,
        comment=comment.strip(),
        actor=ctx.actor,
    )
    ctx.audit(
        ("inventory.StockItem", str(item.pk)), delta=delta, reason=reason, unit_cost=str(unit_cost or "")
    )
    return movement


@use_case(permission="inventory.adjust_stock", audit="inventory.correct")
def correct_movement(ctx: UseCaseContext, *, movement_id: UUID, comment: str) -> StockMovement:
    """BR-22 : une erreur se corrige par un mouvement CORRECTION lié, de sens opposé."""
    original = StockMovement.objects.select_related("stock_item").get(pk=movement_id)
    if original.kind in ("ALLOCATE", "RELEASE", "CORRECTION", "SALE"):
        raise BusinessRuleViolation(
            "not_correctable", "Ce mouvement se corrige par l'opération inverse (vente, allocation)."
        )
    if original.corrections.exists():
        raise BusinessRuleViolation("already_corrected", "Ce mouvement est déjà corrigé.")
    if not comment.strip():
        raise BusinessRuleViolation("comment", "Le commentaire est obligatoire.", field="comment")
    item = lock_item(original.stock_item.product_id)
    movement = post_movement(
        item,
        kind="CORRECTION",
        idempotency_key=f"correct:{original.pk}",
        delta_on_hand=-original.delta_on_hand,
        comment=comment.strip(),
        corrects=original,
        actor=ctx.actor,
    )
    ctx.audit(("inventory.StockItem", str(item.pk)), corrected=str(original.pk))
    return movement


@use_case(permission="inventory.adjust_stock", audit="inventory.minimum")
def set_minimum(ctx: UseCaseContext, *, product_id: UUID, tracking: str, minimum_quantity: int) -> None:
    if minimum_quantity < 0:
        raise BusinessRuleViolation("minimum", "Seuil invalide.", field="minimum_quantity")
    ensure_item(product_id, tracking)
    StockItem.objects.filter(product_id=product_id).update(minimum_quantity=minimum_quantity)
    ctx.audit(("catalog.Product", str(product_id)), minimum_quantity=minimum_quantity)


# --- Allocations (appelées par `sales` dans ses cas d'usage) ------------------------------------


def _expire_due(item: StockItem, ctx: UseCaseContext) -> None:
    """§7.6 : une nouvelle allocation libère d'abord les allocations échues du même article."""
    now = time.now()
    for alloc in Allocation.objects.select_for_update().filter(
        stock_item=item, status=AllocationStatus.ACTIVE, expires_at__lte=now
    ):
        _close(alloc, item, AllocationStatus.EXPIRED, "Échéance dépassée", ctx)
        ctx.emit(AllocationExpired(allocation_id=alloc.pk, product_id=item.product_id, holder=alloc.holder))


def _close(alloc: Allocation, item: StockItem, target: str, reason: str, ctx: UseCaseContext) -> None:
    post_movement(
        item,
        kind="RELEASE",
        idempotency_key=f"{target.lower()}:{alloc.pk}",
        delta_allocated=-alloc.quantity,
        comment=reason,
        reference=alloc.holder,
        actor=ctx.actor,
    )
    alloc.released_reason = reason[:200]
    alloc.save(update_fields=["released_reason", "updated_at"])
    alloc.transition_to(target, ctx=ctx, reason=reason)


def allocate(
    ctx: UseCaseContext, *, product_id: UUID, quantity: int, holder: str, expires_at: datetime | None
) -> Allocation:
    """Réserve du stock. Lève StockUnavailable si la quantité disponible est insuffisante (BR-21)."""
    if quantity <= 0:
        raise BusinessRuleViolation("quantity", "Quantité invalide.")
    item = StockItem.objects.select_for_update().filter(product_id=product_id).first()
    if item is None:
        raise StockUnavailable(0)
    _expire_due(item, ctx)
    alloc = Allocation.objects.create(
        stock_item=item, quantity=quantity, holder=holder, expires_at=expires_at
    )
    post_movement(
        item,
        kind="ALLOCATE",
        idempotency_key=f"allocate:{alloc.pk}",
        delta_allocated=quantity,
        reference=holder,
        actor=ctx.actor,
    )
    return alloc


def release(ctx: UseCaseContext, *, allocation_id: UUID, reason: str) -> None:
    alloc = Allocation.objects.select_for_update().get(pk=allocation_id)
    if alloc.status != AllocationStatus.ACTIVE:
        return
    item = lock_item(alloc.stock_item.product_id)
    _close(alloc, item, AllocationStatus.RELEASED, reason, ctx)


def consume(
    ctx: UseCaseContext,
    *,
    allocation_id: UUID,
    reference: str = "",
    quantity: int | None = None,
    idempotency_key: str = "",
) -> StockMovement:
    """Remise au client : l'allocation devient une sortie de stock au coût du moment (STK-09).

    `quantity` : remise partielle (SAL-13) ; le reste de l'allocation demeure actif.
    """
    alloc = Allocation.objects.select_for_update().get(pk=allocation_id)
    if alloc.status != AllocationStatus.ACTIVE:
        raise BusinessRuleViolation("allocation_closed", "Cette allocation n'est plus active.")
    qty = alloc.quantity if quantity is None else quantity
    if qty <= 0 or qty > alloc.quantity:
        raise BusinessRuleViolation("quantity", "Quantité remise supérieure à la quantité réservée.")
    item = lock_item(alloc.stock_item.product_id)
    movement = post_movement(
        item,
        kind="SALE",
        idempotency_key=idempotency_key or f"consume:{alloc.pk}",
        delta_on_hand=-qty,
        delta_allocated=-qty,
        reference=reference or alloc.holder,
        actor=ctx.actor,
    )
    if qty == alloc.quantity:
        alloc.transition_to(AllocationStatus.CONSUMED, ctx=ctx)
    else:
        alloc.quantity -= qty
        alloc.save(update_fields=["quantity", "updated_at"])
    return movement


def receive(
    ctx: UseCaseContext,
    *,
    product_id: UUID,
    tracking: str,
    quantity: int,
    unit_cost: Decimal,
    reference: str,
    idempotency_key: str,
    kind: str = "PURCHASE_RECEIPT",
) -> StockMovement:
    """Entrée de stock (réception, achat direct, retour client). Appelée dans un cas d'usage."""
    if quantity <= 0:
        raise BusinessRuleViolation("quantity", "Quantité reçue invalide.")
    ensure_item(product_id, tracking)
    item = lock_item(product_id)
    return post_movement(
        item,
        kind=kind,
        idempotency_key=idempotency_key,
        delta_on_hand=quantity,
        unit_cost=unit_cost,
        reference=reference,
        actor=ctx.actor,
    )


def issue(
    ctx: UseCaseContext,
    *,
    product_id: UUID,
    quantity: int,
    reference: str,
    idempotency_key: str,
    kind: str = "SUPPLIER_RETURN",
    unit_cost: Decimal | None = None,
) -> StockMovement:
    """Sortie hors vente (retour fournisseur). Le coût de sortie est celui de la réception d'origine
    s'il est fourni, sinon le PMP du moment (STK-09) ; le PMP n'est pas modifié par une sortie."""
    if quantity <= 0:
        raise BusinessRuleViolation("quantity", "Quantité invalide.")
    item = lock_item(product_id)
    return post_movement(
        item,
        kind=kind,
        idempotency_key=idempotency_key,
        delta_on_hand=-quantity,
        unit_cost=unit_cost,
        reference=reference,
        actor=ctx.actor,
    )


@use_case(permission="inventory.adjust_stock", audit="inventory.allocation.release")
def release_allocation(ctx: UseCaseContext, *, allocation_id: UUID, reason: str) -> None:
    if not reason.strip():
        raise BusinessRuleViolation("reason", "Indiquez le motif.", field="reason")
    release(ctx, allocation_id=allocation_id, reason=reason.strip())
    ctx.audit(("inventory.Allocation", str(allocation_id)), reason=reason)


# --- Inventaires (STK-06) -----------------------------------------------------------------------


@use_case(permission="inventory.adjust_stock", audit="inventory.count.open")
def open_count(ctx: UseCaseContext, *, label: str, product_ids: list[UUID], scope: dict) -> StockCount:
    items = list(StockItem.objects.filter(product_id__in=product_ids))
    if not items:
        raise BusinessRuleViolation("empty_scope", "Aucun article de stock dans cette sélection.")
    count = StockCount.objects.create(
        label=label.strip()[:120] or "Inventaire", scope=scope, opened_by=ctx.actor
    )
    StockCountLine.objects.bulk_create(
        StockCountLine(count=count, stock_item=i, expected=i.on_hand) for i in items
    )
    ctx.audit(count, label=label, lines=len(items))
    return count


@use_case(permission="inventory.adjust_stock", audit="inventory.count.record")
def record_counts(ctx: UseCaseContext, *, count_id: UUID, counted: dict[UUID, int]) -> None:
    count = StockCount.objects.select_for_update().get(pk=count_id)
    if count.status != CountStatus.OPEN:
        raise BusinessRuleViolation("count_closed", "Cet inventaire est clos.")
    for line in count.lines.all():
        if line.pk in counted:
            value = counted[line.pk]
            if value is not None and value < 0:
                raise BusinessRuleViolation("counted", "Quantité comptée invalide.")
            StockCountLine.objects.filter(pk=line.pk).update(counted=value)
    ctx.audit(count, recorded=len(counted))


@use_case(permission="inventory.adjust_stock", audit="inventory.count.validate")
def validate_count(ctx: UseCaseContext, *, count_id: UUID, comment: str) -> StockCount:
    """Les écarts validés génèrent les ajustements en une seule transaction."""
    count = StockCount.objects.select_for_update().get(pk=count_id)
    lines = list(count.lines.select_related("stock_item"))
    if any(line.counted is None for line in lines):
        raise BusinessRuleViolation("incomplete", "Saisissez toutes les quantités comptées.")
    count.transition_to(CountStatus.VALIDATED, ctx=ctx)
    adjustments = 0
    for line in lines:
        item = lock_item(line.stock_item.product_id)
        delta = line.counted - item.on_hand
        if delta:
            post_movement(
                item,
                kind="ADJUSTMENT",
                idempotency_key=f"count:{count.pk}:{line.pk}",
                delta_on_hand=delta,
                unit_cost=item.average_cost if delta > 0 else None,
                reason=AdjustmentReason.INVENTORY,
                comment=(comment.strip() or f"Inventaire {count.label}"),
                reference=f"inventaire:{count.pk}",
                actor=ctx.actor,
            )
            adjustments += 1
    StockCount.objects.filter(pk=count.pk).update(validated_by=ctx.actor, validated_at=time.now())
    ctx.audit(count, adjustments=adjustments)
    return count


@use_case(permission="inventory.adjust_stock", audit="inventory.count.cancel")
def cancel_count(ctx: UseCaseContext, *, count_id: UUID, reason: str) -> None:
    count = StockCount.objects.select_for_update().get(pk=count_id)
    count.transition_to(CountStatus.CANCELLED, ctx=ctx, reason=reason)
    ctx.audit(count, reason=reason)
