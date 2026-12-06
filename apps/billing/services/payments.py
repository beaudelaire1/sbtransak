"""Règlements, contre-passations, remboursements (SPEC §5.12 BIL-06 à BIL-11, §8.5).

Un règlement est affecté à une commande puis, au fil des émissions, aux factures et factures d'acompte
émises de la commande, de la plus ancienne à la plus récente. Un règlement est immuable : une erreur se
corrige par une contre-passation (règlement négatif lié, affectations miroir).
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from uuid import UUID

from django.db.models import Sum

from apps.billing.events import PaymentRecorded
from apps.billing.models import Invoice, Payment, PaymentAllocation, Refund
from apps.billing.services.invoicing import ZERO, lock_order, outstanding
from apps.core import api as core
from apps.core import time
from apps.core.errors import BusinessRuleViolation
from apps.core.money import round_cents
from apps.core.usecase import UseCaseContext, use_case
from apps.parties import api as parties
from apps.sales import api as sales

PAYABLE_ORDER_STATUSES = ("CONFIRMED", "COMPLETED")


def _sum(qs, field: str = "amount") -> Decimal:
    return qs.aggregate(s=Sum(field))["s"] or ZERO


def net_paid(order_id: UUID) -> Decimal:
    """§9.4 : règlements (contre-passations comprises) − remboursements."""
    return _sum(Payment.objects.filter(order_id=order_id)) - _sum(
        Refund.objects.filter(payment__order_id=order_id)
    )


def cash_total(order_id: UUID) -> Decimal:
    """Cumul des espèces encaissées sur la commande, net des contre-passations (BR-41)."""
    return _sum(Payment.objects.filter(order_id=order_id, method="CASH"))


def cash_limit(customer_id: UUID) -> Decimal:
    s = core.sales_settings()
    return (
        s.cash_limit_resident if parties.fiscal_residence(customer_id) == "FR" else s.cash_limit_non_resident
    )


def _free(payment: Payment) -> Decimal:
    """Part d'un règlement encore disponible pour une facture."""
    used = _sum(payment.allocations.all()) + _sum(payment.refunds.all())
    return max(payment.amount - used, ZERO)


def allocate_order(order_id: UUID) -> None:
    """BIL-07 : affecte les règlements libres aux factures émises ayant un reste dû (ordre chronologique).

    Appelé sous le verrou de la commande (émission d'une facture, enregistrement d'un règlement).
    """
    payments = Payment.objects.filter(order_id=order_id, amount__gt=0, reversal__isnull=True).order_by(
        "received_at", "created_at"
    )
    pool = [[p, free] for p in payments if (free := _free(p)) > 0]
    if not pool:
        return
    invoices = Invoice.objects.filter(
        order_id=order_id, status="ISSUED", kind__in=["DEPOSIT", "INVOICE"]
    ).order_by("issued_at")
    for invoice in invoices:
        due = outstanding(invoice)
        while due > 0 and pool:
            entry = pool[0]
            take = min(due, entry[1])
            PaymentAllocation.objects.create(payment=entry[0], invoice=invoice, amount=take)
            due -= take
            entry[1] -= take
            if entry[1] <= 0:
                pool.pop(0)
        if not pool:
            return


def _record(
    ctx: UseCaseContext,
    *,
    order,
    amount: Decimal,
    method: str,
    idempotency_key: str,
    received_at: datetime | None = None,
    reference: str = "",
) -> Payment:
    payment = Payment.objects.create(
        order_id=order.id,
        customer_id=order.customer_id,
        amount=amount,
        method=method,
        received_at=received_at or time.now(),
        reference=reference.strip()[:120],
        idempotency_key=idempotency_key,
        recorded_by=ctx.actor,
    )
    allocate_order(order.id)
    ctx.emit(PaymentRecorded(payment_id=payment.pk, order_id=order.id, amount=str(amount), method=method))
    ctx.audit(payment, order=order.number, amount=str(amount), method=method)
    return payment


def _validated_amount(order, amount: Decimal) -> Decimal:
    amount = round_cents(Decimal(amount))
    if amount <= 0:
        raise BusinessRuleViolation("amount", "Montant invalide.", field="amount")
    balance = order.total - net_paid(order.id)
    if amount > balance:
        raise BusinessRuleViolation(
            "overpayment", f"Le règlement dépasse le reste à payer ({balance} €).", field="amount"
        )
    return amount


@use_case(permission="billing.record_payment", audit="billing.payment.record")
def record_payment(
    ctx: UseCaseContext,
    *,
    order_id: UUID,
    amount: Decimal,
    method: str,
    idempotency_key: str,
    received_at: datetime | None = None,
    reference: str = "",
) -> Payment:
    """BIL-06, BIL-10, BIL-11 : règlement au comptoir, moyens activés (D-05), plafond des espèces."""
    key = (idempotency_key or "").strip()[:80]
    if not key:
        raise BusinessRuleViolation("idempotency", "Clé d'idempotence manquante.")
    existing = Payment.objects.filter(idempotency_key=key).first()
    if existing is not None:
        if existing.order_id != order_id:
            raise BusinessRuleViolation(
                "idempotency", "Clé d'idempotence déjà utilisée pour une autre commande."
            )
        return existing
    if method not in core.sales_settings().payment_methods:
        raise BusinessRuleViolation(
            "method_disabled",
            "Ce moyen de paiement n'est pas activé dans les paramètres (D-05).",
            field="method",
        )
    lock_order(order_id)
    order = sales.order(order_id)
    if order.status not in PAYABLE_ORDER_STATUSES:
        raise BusinessRuleViolation("order_status", "Un règlement porte sur une commande confirmée.")
    amount = _validated_amount(order, amount)
    if method == "CASH":
        cumulated = cash_total(order_id) + amount
        limit = cash_limit(order.customer_id)
        if cumulated > limit:
            raise BusinessRuleViolation(
                "cash_limit",
                f"Paiement en espèces refusé : le cumul ({cumulated} €) dépasserait le plafond de {limit} € "
                "applicable à la résidence fiscale du client (BR-41).",
                field="amount",
            )
        threshold = core.sales_settings().cash_limit_resident
        if cumulated > threshold and not parties.has_identity_record(order.customer_id):
            raise BusinessRuleViolation(
                "identity_required",
                f"Au-delà de {threshold} € en espèces, enregistrez d'abord un justificatif "
                "d'identité du client.",
                field="amount",
            )
    if received_at and received_at > time.now():
        raise BusinessRuleViolation("received_at", "La date d'encaissement ne peut pas être future.")
    return _record(
        ctx,
        order=order,
        amount=amount,
        method=method,
        idempotency_key=key,
        received_at=received_at,
        reference=reference,
    )


def record_online_payment(
    ctx: UseCaseContext, *, order_id: UUID, amount: Decimal, idempotency_key: str, reference: str
):
    """Paiement en ligne confirmé par un webhook signé (BR-43). À appeler dans un cas d'usage public.

    Idempotent par clé. N'applique ni la liste des moyens au comptoir ni le plafond des espèces.
    """
    existing = Payment.objects.filter(idempotency_key=idempotency_key).first()
    if existing is not None:
        return existing
    lock_order(order_id)
    order = sales.order(order_id)
    amount = round_cents(Decimal(amount))
    return _record(
        ctx, order=order, amount=amount, method="CARD", idempotency_key=idempotency_key, reference=reference
    )


@use_case(permission="billing.reverse_payment", audit="billing.payment.reverse")
def reverse_payment(ctx: UseCaseContext, *, payment_id: UUID, reason: str) -> Payment:
    """BIL-08 : contre-passation (règlement négatif lié) avec motif ; affectations annulées en miroir."""
    if not reason.strip():
        raise BusinessRuleViolation("reason", "Indiquez le motif de la contre-passation.", field="reason")
    original = Payment.objects.get(pk=payment_id)
    lock_order(original.order_id)
    original = Payment.objects.select_for_update().get(pk=payment_id)
    if original.amount <= 0:
        raise BusinessRuleViolation("not_reversible", "Une contre-passation ne se contre-passe pas.")
    if Payment.objects.filter(reverses=original).exists():
        raise BusinessRuleViolation("already_reversed", "Ce règlement est déjà contre-passé.")
    if original.refunds.exists():
        raise BusinessRuleViolation(
            "refunded", "Ce règlement a été remboursé en partie : il ne peut être contre-passé."
        )
    reversal = Payment.objects.create(
        order_id=original.order_id,
        customer_id=original.customer_id,
        amount=-original.amount,
        method=original.method,
        received_at=time.now(),
        reference=original.reference,
        reverses=original,
        reason=reason.strip()[:300],
        idempotency_key=f"reverse:{original.pk}",
        recorded_by=ctx.actor,
    )
    for invoice_id, amount in (
        original.allocations.values("invoice_id").annotate(s=Sum("amount")).values_list("invoice_id", "s")
    ):
        if amount:
            PaymentAllocation.objects.create(payment=reversal, invoice_id=invoice_id, amount=-amount)
    allocate_order(original.order_id)
    ctx.audit(original, reversal=str(reversal.pk), amount=str(original.amount), reason=reversal.reason)
    return reversal


def refundable(payment: Payment) -> Decimal:
    if payment.amount <= 0 or Payment.objects.filter(reverses=payment).exists():
        return ZERO
    return payment.amount - _sum(payment.refunds.all())


@use_case(permission="billing.refund_payment", audit="billing.payment.refund")
def refund_payment(
    ctx: UseCaseContext,
    *,
    payment_id: UUID,
    amount: Decimal,
    method: str,
    reason: str,
    idempotency_key: str,
    credit_note_id: UUID | None = None,
) -> Refund:
    """BIL-09, BR-42 : plafonné à l'encaissé non remboursé du règlement, vérifié sous verrou."""
    if not reason.strip():
        raise BusinessRuleViolation("reason", "Indiquez le motif du remboursement.", field="reason")
    key = (idempotency_key or "").strip()[:80]
    existing = Refund.objects.filter(idempotency_key=key).first() if key else None
    if existing is not None:
        return existing
    if not key:
        raise BusinessRuleViolation("idempotency", "Clé d'idempotence manquante.")
    payment = Payment.objects.get(pk=payment_id)
    lock_order(payment.order_id)
    payment = Payment.objects.select_for_update().get(pk=payment_id)
    amount = round_cents(Decimal(amount))
    if amount <= 0:
        raise BusinessRuleViolation("amount", "Montant invalide.", field="amount")
    ceiling = refundable(payment)
    if amount > ceiling:
        raise BusinessRuleViolation(
            "over_refund", f"Le remboursement dépasse l'encaissé non remboursé ({ceiling} €).", field="amount"
        )
    if method not in {m for m, _ in Payment._meta.get_field("method").choices}:
        raise BusinessRuleViolation("method", "Moyen de remboursement inconnu.", field="method")
    if (
        credit_note_id
        and not Invoice.objects.filter(
            pk=credit_note_id, kind="CREDIT_NOTE", status="ISSUED", order_id=payment.order_id
        ).exists()
    ):
        raise BusinessRuleViolation("credit_note", "Avoir inconnu pour cette commande.")
    refund = Refund.objects.create(
        payment=payment,
        amount=amount,
        method=method,
        reason=reason.strip()[:300],
        refunded_at=time.now(),
        credit_note_id=credit_note_id,
        idempotency_key=key,
        recorded_by=ctx.actor,
    )
    ctx.audit(refund, payment=str(payment.pk), amount=str(amount), method=method)
    return refund
