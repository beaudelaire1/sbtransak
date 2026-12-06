"""Façade publique du module `billing`.

Seul point d'entrée autorisé pour les autres modules (règle R2).
Fonctions et DTO immuables uniquement.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from django.db.models import Q, Sum

from apps.billing.domain.states import (
    INVOICING_STATUS_LABELS,
    PAYMENT_STATUS_LABELS,
    InvoiceStatus,
    invoicing_status,
    payment_status,
)
from apps.billing.models import METHODS, Invoice, InvoiceLine, Payment, Refund
from apps.billing.services.invoicing import (
    ZERO,
    cancellation_problems,
    creditable_total,
    deposits_balance,
    discard_invoice,
    invoiceable,
    invoiced_quantities,
    issuance_problems,
    issue_invoice,
    outstanding,
    prepare_credit_note,
    prepare_deposit,
    prepare_invoice,
)
from apps.billing.services.online import (
    amount_due_online,
    online_payment_available,
    order_id_from_token,
    payment_token,
    receive_webhook,
    start_checkout,
)
from apps.billing.services.payments import (
    cash_limit,
    cash_total,
    net_paid,
    record_online_payment,
    record_payment,
    refund_payment,
    refundable,
    reverse_payment,
)

METHOD_LABELS = dict(METHODS)


def _actor(user) -> str:
    return (user.get_full_name() or user.email) if user else "Système"


# --- Factures ---------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class InvoiceLineView:
    id: UUID
    order_line_id: UUID | None
    description: str
    sku: str
    quantity: int
    unit_price: Decimal
    discount_amount: Decimal
    tax_rate: Decimal
    net: Decimal
    tax: Decimal
    total: Decimal


@dataclass(frozen=True, slots=True)
class InvoiceView:
    id: UUID
    kind: str
    kind_label: str
    number: str
    status: str
    status_label: str
    order_id: UUID
    order_number: str
    customer_id: UUID
    customer_name: str
    issue_date: date | None
    due_date: date | None
    subtotal: Decimal
    discount_total: Decimal
    tax_total: Decimal
    total: Decimal
    deducted_deposits: Decimal
    outstanding: Decimal
    creditable: Decimal
    credited_invoice_id: UUID | None
    credited_invoice_number: str
    reason: str
    legal_mentions: str
    has_pdf: bool
    pdf_sha256: str
    created_at: datetime
    issued_at: datetime | None
    issued_by: str
    seller: dict
    customer: dict
    lines: tuple[InvoiceLineView, ...] = ()

    @property
    def label(self) -> str:
        return self.number or f"{self.kind_label} (brouillon)"

    @property
    def is_draft(self) -> bool:
        return self.status == InvoiceStatus.DRAFT

    @property
    def amount_due(self) -> Decimal:
        return self.total - self.deducted_deposits


def _invoice(inv: Invoice, *, full: bool, order_numbers: dict | None = None) -> InvoiceView:
    issued = inv.status == InvoiceStatus.ISSUED
    lines: tuple[InvoiceLineView, ...] = ()
    if full:
        lines = tuple(
            InvoiceLineView(
                id=x.pk,
                order_line_id=x.order_line_id,
                description=x.description_snapshot,
                sku=x.sku_snapshot,
                quantity=x.quantity,
                unit_price=x.unit_price,
                discount_amount=x.discount_amount,
                tax_rate=x.tax_rate,
                net=x.line_net,
                tax=x.line_tax,
                total=x.line_total,
            )
            for x in inv.lines.all()
        )
    snapshot = inv.customer_snapshot or {}
    return InvoiceView(
        id=inv.pk,
        kind=inv.kind,
        kind_label=inv.get_kind_display(),
        number=inv.number or "",
        status=inv.status,
        status_label=inv.get_status_display(),
        order_id=inv.order_id,
        order_number=(order_numbers or {}).get(inv.order_id, "") or inv.order.number,
        customer_id=inv.customer_id,
        customer_name=snapshot.get("name") or inv.customer.display_name,
        issue_date=inv.issue_date,
        due_date=inv.due_date,
        subtotal=inv.subtotal,
        discount_total=inv.discount_total,
        tax_total=inv.tax_total,
        total=inv.total,
        deducted_deposits=inv.deducted_deposits,
        outstanding=max(outstanding(inv), ZERO) if issued and full else ZERO,
        creditable=creditable_total(inv) if issued and full and inv.kind != "CREDIT_NOTE" else ZERO,
        credited_invoice_id=inv.credited_invoice_id,
        credited_invoice_number=inv.credited_invoice.number if inv.credited_invoice_id else "",
        reason=inv.reason,
        legal_mentions=inv.legal_mentions,
        has_pdf=bool(inv.pdf_id),
        pdf_sha256=inv.pdf_sha256,
        created_at=inv.created_at,
        issued_at=inv.issued_at,
        issued_by=_actor(inv.issued_by) if inv.issued_by_id else "",
        seller=inv.seller_snapshot or {},
        customer=snapshot,
        lines=lines,
    )


def invoices(
    *,
    status: str = "",
    kind: str = "",
    order_id: UUID | None = None,
    customer_id: UUID | None = None,
    query: str = "",
    limit: int = 500,
) -> list[InvoiceView]:
    qs = Invoice.objects.select_related("order", "customer", "credited_invoice", "issued_by").order_by(
        "-issued_at", "-created_at"
    )
    if status:
        qs = qs.filter(status=status)
    if kind:
        qs = qs.filter(kind=kind)
    if order_id:
        qs = qs.filter(order_id=order_id)
    if customer_id:
        qs = qs.filter(customer_id=customer_id)
    if query.strip():
        from apps.parties import api as parties

        q = query.strip()
        qs = qs.filter(
            Q(number__icontains=q)
            | Q(order__number__icontains=q)
            | Q(customer_id__in=parties.search_party_ids(q))
        )
    return [_invoice(i, full=False) for i in qs[:limit]]


def invoice(invoice_id: UUID) -> InvoiceView:
    inv = Invoice.objects.select_related("order", "customer", "credited_invoice", "issued_by").get(
        pk=invoice_id
    )
    return _invoice(inv, full=True)


def invoice_pdf(invoice_id: UUID):
    return Invoice.objects.select_related("pdf").get(pk=invoice_id).pdf


def invoice_history(invoice_id: UUID) -> list[dict]:
    inv = Invoice.objects.get(pk=invoice_id)
    return [
        {
            "at": c.created_at,
            "from_status": dict(InvoiceStatus.choices).get(c.from_status, c.from_status),
            "to_status": dict(InvoiceStatus.choices).get(c.to_status, c.to_status),
            "actor": _actor(c.actor),
            "reason": c.reason,
        }
        for c in inv.status_changes.select_related("actor").order_by("created_at")
    ]


def drafts_count() -> int:
    return Invoice.objects.filter(status="DRAFT").count()


# --- Règlements -------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class PaymentView:
    id: UUID
    order_id: UUID
    order_number: str
    customer_id: UUID
    amount: Decimal
    method: str
    method_label: str
    received_at: datetime
    reference: str
    reason: str
    is_reversal: bool
    reversed: bool
    refunded: Decimal
    refundable: Decimal
    recorded_by: str
    allocations: tuple[tuple[str, Decimal], ...] = ()


@dataclass(frozen=True, slots=True)
class RefundView:
    id: UUID
    payment_id: UUID
    order_number: str
    amount: Decimal
    method_label: str
    reason: str
    refunded_at: datetime
    credit_note_number: str
    recorded_by: str


def _payment(p: Payment) -> PaymentView:
    refunded = sum((r.amount for r in p.refunds.all()), ZERO)
    is_reversed = hasattr(p, "reversal")
    return PaymentView(
        id=p.pk,
        order_id=p.order_id,
        order_number=p.order.number,
        customer_id=p.customer_id,
        amount=p.amount,
        method=p.method,
        method_label=METHOD_LABELS.get(p.method, p.method),
        received_at=p.received_at,
        reference=p.reference,
        reason=p.reason,
        is_reversal=p.reverses_id is not None,
        reversed=is_reversed,
        refunded=refunded,
        refundable=refundable(p),
        recorded_by=_actor(p.recorded_by),
        allocations=tuple((a.invoice.number or "", a.amount) for a in p.allocations.all()),
    )


def payments(
    *,
    order_id: UUID | None = None,
    method: str = "",
    start: date | None = None,
    end: date | None = None,
    limit: int = 500,
) -> list[PaymentView]:
    qs = Payment.objects.select_related("order", "recorded_by").prefetch_related(
        "refunds", "allocations__invoice"
    )
    if order_id:
        qs = qs.filter(order_id=order_id)
    if method:
        qs = qs.filter(method=method)
    if start:
        qs = qs.filter(received_at__date__gte=start)
    if end:
        qs = qs.filter(received_at__date__lte=end)
    return [_payment(p) for p in qs.order_by("-received_at", "-created_at")[:limit]]


def payment(payment_id: UUID) -> PaymentView:
    return _payment(
        Payment.objects.select_related("order", "recorded_by")
        .prefetch_related("refunds", "allocations__invoice")
        .get(pk=payment_id)
    )


def refunds(*, order_id: UUID | None = None, limit: int = 500) -> list[RefundView]:
    qs = Refund.objects.select_related("payment__order", "credit_note", "recorded_by")
    if order_id:
        qs = qs.filter(payment__order_id=order_id)
    return [
        RefundView(
            id=r.pk,
            payment_id=r.payment_id,
            order_number=r.payment.order.number,
            amount=r.amount,
            method_label=METHOD_LABELS.get(r.method, r.method),
            reason=r.reason,
            refunded_at=r.refunded_at,
            credit_note_number=r.credit_note.number if r.credit_note_id else "",
            recorded_by=_actor(r.recorded_by),
        )
        for r in qs.order_by("-refunded_at")[:limit]
    ]


# --- Situation financière d'une commande ------------------------------------------------------


@dataclass(frozen=True, slots=True)
class OrderFinance:
    order_id: UUID
    total: Decimal
    net_paid: Decimal
    balance: Decimal
    payment_status: str
    payment_status_label: str
    invoicing_status: str
    invoicing_status_label: str
    invoiceable: dict
    deposits: Decimal
    cash_total: Decimal
    cash_limit: Decimal


def order_finance(order_id: UUID) -> OrderFinance:
    from apps.sales import api as sales

    order = sales.order(order_id)
    paid = net_paid(order_id)
    invoiced = invoiced_quantities(order_id)
    ordered = sum(x.quantity for x in order.lines)
    inv_status = invoicing_status(ordered, min(sum(invoiced.values()), ordered) if invoiced else 0)
    pay_status = payment_status(paid, order.total)
    return OrderFinance(
        order_id=order_id,
        total=order.total,
        net_paid=paid,
        balance=order.total - paid,
        payment_status=pay_status,
        payment_status_label=PAYMENT_STATUS_LABELS[pay_status],
        invoicing_status=inv_status,
        invoicing_status_label=INVOICING_STATUS_LABELS[inv_status],
        invoiceable=invoiceable(order) if order.status in ("CONFIRMED", "COMPLETED") else {},
        deposits=deposits_balance(order_id),
        cash_total=cash_total(order_id),
        cash_limit=cash_limit(order.customer_id),
    )


def paid_amounts(order_ids) -> dict[UUID, Decimal]:
    ids = list(order_ids)
    paid = dict(
        Payment.objects.filter(order_id__in=ids)
        .values("order_id")
        .annotate(s=Sum("amount"))
        .values_list("order_id", "s")
    )
    refunded = dict(
        Refund.objects.filter(payment__order_id__in=ids)
        .values("payment__order_id")
        .annotate(s=Sum("amount"))
        .values_list("payment__order_id", "s")
    )
    return {i: (paid.get(i) or ZERO) - (refunded.get(i) or ZERO) for i in ids}


# --- Espace client (ACC-02, ACC-03, ACC-06) ---------------------------------------------------


def customer_invoices(customer_id: UUID) -> list[InvoiceView]:
    """Factures, acomptes et avoirs émis du client. Les brouillons ne lui sont jamais montrés."""
    return invoices(customer_id=customer_id, status=InvoiceStatus.ISSUED)


def customer_invoice_pdf(number: str, customer_id: UUID):
    inv = (
        Invoice.objects.select_related("pdf")
        .filter(number=number, customer_id=customer_id, status=InvoiceStatus.ISSUED)
        .first()
    )
    return inv.pdf if inv else None


def customer_payments(customer_id: UUID) -> list[PaymentView]:
    qs = (
        Payment.objects.select_related("order", "recorded_by")
        .prefetch_related("refunds", "allocations__invoice")
        .filter(customer_id=customer_id)
    )
    return [_payment(p) for p in qs.order_by("-received_at", "-created_at")[:500]]


def dashboard_counts() -> dict[str, int]:
    """Indicateurs du tableau de bord (BO-02)."""
    from apps.sales import api as sales

    to_invoice = 0
    for o in sales.orders(status="CONFIRMED", limit=300):
        if o.fulfillment_status != "NOT_FULFILLED" and any(invoiceable(sales.order(o.id)).values()):
            to_invoice += 1
    return {"invoice_drafts": drafts_count(), "orders_to_invoice": to_invoice}


# --- Exports comptables (BIL-13) --------------------------------------------------------------

SALES_JOURNAL_HEADER = [
    "Date", "Pièce", "Type", "Commande", "Client", "SIRET client", "Total HT", "TVA", "Total TTC",
    "Acomptes déduits", "Facture d'origine",
]  # fmt: skip
CASH_JOURNAL_HEADER = ["Date", "Type", "Commande", "Client", "Moyen", "Montant", "Référence", "Motif"]


def _fmt(value: Decimal) -> str:
    return f"{value:.2f}".replace(".", ",")


def sales_journal(start: date, end: date) -> list[list[str]]:
    """Journal des ventes : factures, factures d'acompte et avoirs émis sur la période (avoirs en négatif)."""
    rows = []
    qs = (
        Invoice.objects.filter(status="ISSUED", issue_date__gte=start, issue_date__lte=end)
        .select_related("order", "credited_invoice")
        .order_by("issue_date", "number")
    )
    for inv in qs:
        sign = -1 if inv.kind == "CREDIT_NOTE" else 1
        net = inv.total - inv.tax_total
        customer = inv.customer_snapshot or {}
        rows.append(
            [
                inv.issue_date.isoformat(),
                inv.number,
                inv.get_kind_display(),
                inv.order.number,
                customer.get("name", ""),
                customer.get("siret", ""),
                _fmt(sign * net),
                _fmt(sign * inv.tax_total),
                _fmt(sign * inv.total),
                _fmt(inv.deducted_deposits),
                inv.credited_invoice.number if inv.credited_invoice_id else "",
            ]
        )
    return rows


def cash_journal(start: date, end: date) -> list[list[str]]:
    """Journal des encaissements : règlements, contre-passations et remboursements de la période."""
    from apps.core import time

    rows = []
    for p in Payment.objects.filter(received_at__date__gte=start, received_at__date__lte=end).select_related(
        "order", "customer"
    ):
        rows.append(
            (
                p.received_at,
                [
                    time.business_date(p.received_at).isoformat(),
                    "Contre-passation" if p.reverses_id else "Règlement",
                    p.order.number,
                    p.customer.display_name,
                    METHOD_LABELS.get(p.method, p.method),
                    _fmt(p.amount),
                    p.reference,
                    p.reason,
                ],
            )
        )
    for r in Refund.objects.filter(refunded_at__date__gte=start, refunded_at__date__lte=end).select_related(
        "payment__order", "payment__customer"
    ):
        rows.append(
            (
                r.refunded_at,
                [
                    time.business_date(r.refunded_at).isoformat(),
                    "Remboursement",
                    r.payment.order.number,
                    r.payment.customer.display_name,
                    METHOD_LABELS.get(r.method, r.method),
                    _fmt(-r.amount),
                    "",
                    r.reason,
                ],
            )
        )
    return [row for _, row in sorted(rows, key=lambda x: x[0])]


def choice_sets() -> dict[str, list[tuple[str, str]]]:
    return {
        "invoice_kind": list(Invoice.Kind.choices),
        "invoice_status": list(InvoiceStatus.choices),
        "methods": list(METHODS),
    }


# --- Fournisseur pour `sales` (inversion de dépendance) ---------------------------------------


class _SalesBillingProvider:
    def net_paid(self, order_id: UUID) -> Decimal:
        return net_paid(order_id)

    def invoiced_quantities(self, order_id: UUID) -> dict[UUID, int]:
        return invoiced_quantities(order_id)

    def cancellation_problems(self, order_id: UUID) -> list[str]:
        return cancellation_problems(order_id)


sales_provider = _SalesBillingProvider()


# --- Indicateurs (SPEC §9.6), lecture seule pour `reporting` ----------------------------------


def invoiced_figures(start: date, end: date) -> dict[str, Decimal]:
    """CA facturé HT (factures − avoirs, acomptes exclus) et coût des lignes facturées (coût figé)."""
    from django.db.models import DecimalField, ExpressionWrapper, F, Sum

    def net(kind):
        v = Invoice.objects.filter(
            status=InvoiceStatus.ISSUED, kind=kind, issue_date__gte=start, issue_date__lte=end
        ).aggregate(v=Sum(F("total") - F("tax_total")))["v"]
        return v or Decimal("0.00")

    def cost(kind):
        v = InvoiceLine.objects.filter(
            invoice__status=InvoiceStatus.ISSUED,
            invoice__kind=kind,
            invoice__issue_date__gte=start,
            invoice__issue_date__lte=end,
            order_line__unit_cost_snapshot__isnull=False,
        ).aggregate(
            v=Sum(
                ExpressionWrapper(
                    F("quantity") * F("order_line__unit_cost_snapshot"),
                    output_field=DecimalField(max_digits=18, decimal_places=4),
                )
            )
        )["v"]
        return (v or Decimal("0")).quantize(Decimal("0.01"))

    invoiced = net("INVOICE") - net("CREDIT_NOTE")
    cost_total = cost("INVOICE") - cost("CREDIT_NOTE")
    return {"invoiced": invoiced, "cost": cost_total, "margin": invoiced - cost_total}


def cash_in(since: datetime, until: datetime) -> Decimal:
    """CA encaissé : règlements reçus (contre-passations comprises) − remboursements de la période."""
    from django.db.models import Sum

    paid = Payment.objects.filter(received_at__gte=since, received_at__lt=until).aggregate(v=Sum("amount"))[
        "v"
    ]
    refunded = Refund.objects.filter(refunded_at__gte=since, refunded_at__lt=until).aggregate(
        v=Sum("amount")
    )["v"]
    return (paid or Decimal("0.00")) - (refunded or Decimal("0.00"))


def outstanding_total() -> Decimal:
    """Paiements en attente : Σ reste à payer des commandes confirmées et terminées (3 requêtes)."""
    from apps.sales import api as sales

    totals = sales.order_totals(["CONFIRMED", "COMPLETED"])
    paid = dict(
        Payment.objects.filter(order_id__in=list(totals))
        .values("order_id")
        .annotate(v=Sum("amount"))
        .values_list("order_id", "v")
    )
    refunded = dict(
        Refund.objects.filter(payment__order_id__in=list(totals))
        .values("payment__order_id")
        .annotate(v=Sum("amount"))
        .values_list("payment__order_id", "v")
    )
    total = Decimal("0.00")
    for order_id, order_total in totals.items():
        due = order_total - (paid.get(order_id) or ZERO) + (refunded.get(order_id) or ZERO)
        if due > 0:
            total += due
    return total


__all__ = [
    "cash_in",
    "invoiced_figures",
    "outstanding_total",
    "customer_invoice_pdf",
    "customer_invoices",
    "customer_payments",
    "amount_due_online",
    "online_payment_available",
    "order_id_from_token",
    "payment_token",
    "receive_webhook",
    "start_checkout",
    "CASH_JOURNAL_HEADER",
    "METHOD_LABELS",
    "SALES_JOURNAL_HEADER",
    "InvoiceLineView",
    "InvoiceView",
    "OrderFinance",
    "PaymentView",
    "RefundView",
    "cash_journal",
    "choice_sets",
    "dashboard_counts",
    "discard_invoice",
    "drafts_count",
    "invoice",
    "invoice_history",
    "invoice_pdf",
    "invoices",
    "issuance_problems",
    "issue_invoice",
    "net_paid",
    "order_finance",
    "paid_amounts",
    "payment",
    "payments",
    "prepare_credit_note",
    "prepare_deposit",
    "prepare_invoice",
    "record_online_payment",
    "record_payment",
    "refund_payment",
    "refunds",
    "reverse_payment",
    "sales_journal",
    "sales_provider",
]
