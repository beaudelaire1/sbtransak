"""Exécutions (retrait, livraison) et retours clients (SPEC §7.5, §7.8, SAL-13 à SAL-16)."""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
from uuid import UUID

from django.core.exceptions import PermissionDenied
from django.db.models import Q, Sum

from apps.core import time
from apps.core.errors import BusinessRuleViolation
from apps.core.sequences import next_number
from apps.core.usecase import UseCaseContext, use_case
from apps.inventory import api as inventory
from apps.sales.domain.states import FulfillmentStatus, OrderStatus, ReturnStatus
from apps.sales.events import FulfillmentHandedOver, FulfillmentReady, ReturnReceived
from apps.sales.models import (
    CustomerReturn,
    CustomerReturnLine,
    Fulfillment,
    FulfillmentLine,
    Order,
    OrderLine,
)
from apps.sales.services import hooks
from apps.sales.services.pricing import unit_cost
from apps.sales.services.selling import delivered_quantities, refresh_completion

WITHDRAWAL_DAYS = 14


def _number(prefix: str, key: str) -> str:
    year = time.business_year()
    return f"{prefix}-{year}-{next_number(key, str(year)):05d}"


def planned_quantities(order_id: UUID) -> dict[UUID, int]:
    """Quantités engagées : remises, plus celles des exécutions planifiées ou prêtes."""
    rows = (
        OrderLine.objects.filter(order_id=order_id)
        .annotate(
            q=Sum(
                "fulfillment_lines__quantity",
                filter=Q(fulfillment_lines__fulfillment__status__in=["PLANNED", "READY", "HANDED_OVER"]),
            )
        )
        .values_list("pk", "q")
    )
    return {pk: q or 0 for pk, q in rows}


@use_case(permission="sales.prepare_fulfillment", audit="sales.fulfillment.plan")
def plan_fulfillment(
    ctx: UseCaseContext, *, order_id: UUID, quantities: dict[UUID, int], planned_at=None
) -> Fulfillment:
    """§7.5 : lignes confirmées, dans la limite du reste à remettre (exécution partielle permise)."""
    order = Order.objects.select_for_update().get(pk=order_id)
    if order.status != OrderStatus.CONFIRMED:
        raise BusinessRuleViolation("order_not_confirmed", "Seule une commande confirmée se prépare.")
    wanted = {k: v for k, v in quantities.items() if v and v > 0}
    if not wanted:
        raise BusinessRuleViolation("fulfillment_empty", "Indiquez au moins une quantité à remettre.")
    engaged = planned_quantities(order_id)
    lines = {line.pk: line for line in order.lines.all()}
    for line_id, qty in wanted.items():
        line = lines.get(line_id)
        if line is None:
            raise BusinessRuleViolation("line", "Ligne inconnue.")
        if qty > line.quantity - engaged.get(line_id, 0):
            raise BusinessRuleViolation(
                "over_fulfillment",
                f"« {line.description_snapshot} » : {line.quantity - engaged.get(line_id, 0)} "
                "au plus à remettre.",
            )
    fulfillment = Fulfillment.objects.create(
        number=_number("EXE", "fulfillment"),
        order=order,
        method=order.fulfillment_method,
        planned_at=planned_at,
    )
    FulfillmentLine.objects.bulk_create(
        FulfillmentLine(fulfillment=fulfillment, order_line_id=line_id, quantity=qty)
        for line_id, qty in wanted.items()
    )
    return fulfillment


@use_case(permission="sales.prepare_fulfillment", audit="sales.fulfillment.ready")
def mark_ready(ctx: UseCaseContext, *, fulfillment_id: UUID) -> Fulfillment:
    f = Fulfillment.objects.select_for_update().get(pk=fulfillment_id)
    f.transition_to(FulfillmentStatus.READY, ctx=ctx)
    ctx.emit(FulfillmentReady(fulfillment_id=f.pk, order_id=f.order_id))
    return f


@use_case(permission="sales.prepare_fulfillment", audit="sales.fulfillment.cancel")
def cancel_fulfillment(ctx: UseCaseContext, *, fulfillment_id: UUID, reason: str = "") -> Fulfillment:
    f = Fulfillment.objects.select_for_update().get(pk=fulfillment_id)
    f.transition_to(FulfillmentStatus.CANCELLED, ctx=ctx, reason=reason.strip()[:300])
    return f


@use_case(permission="sales.hand_over", audit="sales.fulfillment.hand_over")
def hand_over(
    ctx: UseCaseContext, *, fulfillment_id: UUID, recipient_name: str, override_reason: str = ""
) -> Fulfillment:
    """SAL-13, SAL-14 : consomme les allocations, sort le stock, fige le coût.

    BR-14, étendue à toute commande (décision du 2026-12-11, DECISIONS.md) : les articles, véhicules
    comme pièces, ne sont remis qu'une fois la commande soldée. Seule une dérogation motivée, avec la
    permission `sales.override_vehicle_handover` (direction), lève le blocage ; elle est auditée.
    """
    f = Fulfillment.objects.select_for_update().select_related("order").get(pk=fulfillment_id)
    order = Order.objects.select_for_update().get(pk=f.order_id)
    if order.status != OrderStatus.CONFIRMED:
        raise BusinessRuleViolation("order_not_confirmed", "La commande n'est plus confirmée.")
    if not recipient_name.strip():
        raise BusinessRuleViolation(
            "recipient", "Indiquez le nom de la personne qui reçoit.", field="recipient_name"
        )
    lines = list(f.lines.select_related("order_line"))
    balance = order.total - hooks.billing().net_paid(order.pk)
    if balance > 0:
        if not override_reason.strip():
            raise BusinessRuleViolation(
                "order_unpaid",
                f"Commande non soldée (reste {balance} €) : les articles ne sont remis qu'une fois la "
                "commande payée, sauf dérogation motivée de la direction.",
            )
        if not ctx.has_perm("sales.override_vehicle_handover"):
            raise PermissionDenied("sales.override_vehicle_handover")
        f.override_reason = override_reason.strip()[:300]
        ctx.audit(f, override=f.override_reason, balance=str(balance))
    for fl in lines:
        line = fl.order_line
        if not line.allocation_id:
            raise BusinessRuleViolation(
                "not_allocated", f"« {line.description_snapshot} » n'est pas réservé."
            )
        movement_id, cost = inventory.consume(
            ctx,
            allocation_id=line.allocation_id,
            quantity=fl.quantity,
            reference=f.number,
            idempotency_key=f"fulfil:{fl.pk}",
        )
        fixed = (
            unit_cost(line.product_id, "VEHICLE")
            if line.kind_snapshot == "VEHICLE"
            else (cost or Decimal("0"))
        )
        fl.stock_movement_id, fl.unit_cost = movement_id, fixed
        fl.save(update_fields=["stock_movement_id", "unit_cost", "updated_at"])
        line.unit_cost_snapshot = fixed
        line.save(update_fields=["unit_cost_snapshot", "updated_at"])
    f.recipient_name = recipient_name.strip()[:160]
    f.handed_over_at = time.now()
    f.handed_over_by = ctx.actor
    f.save(
        update_fields=["recipient_name", "handed_over_at", "handed_over_by", "override_reason", "updated_at"]
    )
    f.transition_to(FulfillmentStatus.HANDED_OVER, ctx=ctx)
    ctx.emit(FulfillmentHandedOver(fulfillment_id=f.pk, order_id=order.pk))
    refresh_completion(ctx, order.pk)
    return f


# --- Retours clients --------------------------------------------------------------------------


def returned_quantities(order_id: UUID) -> dict[UUID, int]:
    rows = (
        OrderLine.objects.filter(order_id=order_id)
        .annotate(q=Sum("return_lines__quantity", filter=~Q(return_lines__customer_return__status="REFUSED")))
        .values_list("pk", "q")
    )
    return {pk: q or 0 for pk, q in rows}


def withdrawal_deadline(order_id: UUID):
    """SAL-16 : 14 jours à compter du lendemain de la dernière remise."""
    last = (
        Fulfillment.objects.filter(order_id=order_id, status="HANDED_OVER")
        .order_by("-handed_over_at")
        .values_list("handed_over_at", flat=True)
        .first()
    )
    return time.business_date(last) + timedelta(days=WITHDRAWAL_DAYS) if last else None


@use_case(permission="sales.manage_returns", audit="sales.return.create")
def create_return(
    ctx: UseCaseContext,
    *,
    order_id: UUID,
    reason: str,
    lines: dict[UUID, tuple[int, str]],
    comment: str = "",
) -> CustomerReturn:
    if reason not in CustomerReturn.Reason.values:
        raise BusinessRuleViolation("reason", "Motif de retour inconnu.", field="reason")
    order = Order.objects.select_for_update().get(pk=order_id)
    delivered = delivered_quantities(order_id)
    returned = returned_quantities(order_id)
    wanted = {k: v for k, v in lines.items() if v[0] and v[0] > 0}
    if not wanted:
        raise BusinessRuleViolation("return_empty", "Indiquez au moins une quantité retournée.")
    order_lines = {line.pk: line for line in order.lines.all()}
    for line_id, (qty, disposition) in wanted.items():
        line = order_lines.get(line_id)
        if line is None:
            raise BusinessRuleViolation("line", "Ligne inconnue.")
        if disposition not in CustomerReturnLine.Disposition.values:
            raise BusinessRuleViolation("disposition", "Destination du retour inconnue.")
        if qty > delivered.get(line_id, 0) - returned.get(line_id, 0):
            raise BusinessRuleViolation(
                "over_return", f"« {line.description_snapshot} » : on ne retourne que ce qui a été remis."
            )
    deadline = withdrawal_deadline(order_id) if reason == CustomerReturn.Reason.WITHDRAWAL else None
    if deadline and time.business_date() > deadline:
        raise BusinessRuleViolation(
            "withdrawal_late", f"Délai de rétractation dépassé (échéance le {deadline:%d/%m/%Y})."
        )
    ret = CustomerReturn.objects.create(
        number=_number("RET", "customer_return"),
        order=order,
        reason=reason,
        requested_at=time.now(),
        withdrawal_deadline=deadline,
        comment=comment.strip(),
        created_by=ctx.actor,
    )
    CustomerReturnLine.objects.bulk_create(
        CustomerReturnLine(customer_return=ret, order_line_id=line_id, quantity=qty, disposition=disposition)
        for line_id, (qty, disposition) in wanted.items()
    )
    return ret


@use_case(permission="sales.manage_returns", audit="sales.return.receive")
def receive_return(ctx: UseCaseContext, *, return_id: UUID) -> CustomerReturn:
    """SAL-15 : remise en vente au coût de sortie d'origine, ou rebut.

    L'avoir est préparé par la facturation, sur l'événement `sales.return_received.v1`.
    """
    ret = CustomerReturn.objects.select_for_update().get(pk=return_id)
    for rl in ret.lines.select_related("order_line"):
        if rl.disposition == CustomerReturnLine.Disposition.RESTOCK:
            line = rl.order_line
            cost = (
                FulfillmentLine.objects.filter(order_line=line, fulfillment__status="HANDED_OVER")
                .exclude(unit_cost=None)
                .values_list("unit_cost", flat=True)
                .last()
            )
            rl.stock_movement_id = inventory.receive_return(
                ctx,
                product_id=line.product_id,
                quantity=rl.quantity,
                unit_cost=cost,
                reference=ret.number,
                idempotency_key=f"return:{rl.pk}",
            )
            rl.save(update_fields=["stock_movement_id", "updated_at"])
    ret.transition_to(ReturnStatus.RECEIVED, ctx=ctx)
    ctx.emit(ReturnReceived(return_id=ret.pk, order_id=ret.order_id, number=ret.number))
    return ret


@use_case(permission="sales.manage_returns", audit="sales.return.close")
def close_return(ctx: UseCaseContext, *, return_id: UUID) -> CustomerReturn:
    ret = CustomerReturn.objects.select_for_update().get(pk=return_id)
    ret.transition_to(ReturnStatus.CLOSED, ctx=ctx)
    return ret


@use_case(permission="sales.manage_returns", audit="sales.return.refuse")
def refuse_return(ctx: UseCaseContext, *, return_id: UUID, reason: str) -> CustomerReturn:
    if not reason.strip():
        raise BusinessRuleViolation("reason", "Indiquez le motif du refus.", field="reason")
    ret = CustomerReturn.objects.select_for_update().get(pk=return_id)
    ret.refusal_reason = reason.strip()[:300]
    ret.save(update_fields=["refusal_reason", "updated_at"])
    ret.transition_to(ReturnStatus.REFUSED, ctx=ctx, reason=ret.refusal_reason)
    return ret
