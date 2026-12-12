"""Façade publique du module `sales`.

Seul point d'entrée autorisé pour les autres modules (règle R2).
Fonctions et DTO immuables uniquement.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from apps.sales.domain.progress import FulfillmentFacts, OrderProgress, ProgressStep
from apps.sales.domain.progress import order_progress as _order_progress
from apps.sales.domain.states import FulfillmentStatus, OrderStatus, QuoteStatus, ReturnStatus
from apps.sales.models import (
    CustomerReturn,
    Fulfillment,
    Order,
    OrderLine,
    Quote,
    QuoteVersion,
)
from apps.sales.services.execution import (
    cancel_fulfillment,
    close_return,
    create_return,
    hand_over,
    mark_ready,
    plan_fulfillment,
    planned_quantities,
    receive_return,
    refuse_return,
    returned_quantities,
    withdrawal_deadline,
)
from apps.sales.services.hooks import register_billing_provider
from apps.sales.services.online import (
    CartLineView,
    CartView,
    accept_my_quote,
    add_to_cart,
    cancel_my_order,
    cart_count,
    cart_view,
    merge_session_cart,
    order_id_for_holder,
    purge_expired_carts,
    reject_order,
    request_withdrawal,
    set_cart_quantity,
    submit_online_order,
    withdrawal_status,
)
from apps.sales.services.selling import (
    cancel_order,
    confirm_order,
    convert_quote,
    create_order,
    create_quote,
    decline_quote,
    delivered_quantities,
    expire_quotes,
    record_acceptance,
    refresh_completion,
    remove_order_line,
    remove_quote_line,
    revise_quote,
    send_quote,
    set_order_line,
    set_quote_line,
    update_order,
    update_quote,
)

ZERO = Decimal("0.00")


@dataclass(frozen=True, slots=True)
class LineView:
    id: UUID
    product_id: UUID
    kind: str
    description: str
    sku: str
    quantity: int
    unit_price: Decimal
    discount_kind: str
    discount_value: Decimal
    discount_amount: Decimal
    tax_rate: Decimal
    net: Decimal
    tax: Decimal
    total: Decimal
    price_origin: dict
    allocation_id: UUID | None = None
    unit_cost: Decimal | None = None
    delivered: int = 0
    engaged: int = 0
    returned: int = 0

    @property
    def remaining_to_plan(self) -> int:
        return max(self.quantity - self.engaged, 0)

    @property
    def returnable(self) -> int:
        return max(self.delivered - self.returned, 0)

    @property
    def margin(self) -> Decimal | None:
        """§9.3 : net − quantité × coût figé à la remise."""
        return (
            None
            if self.unit_cost is None
            else self.net - (self.unit_cost * self.quantity).quantize(Decimal("0.01"))
        )


def _line(line, **extra) -> LineView:
    return LineView(
        id=line.pk,
        product_id=line.product_id,
        kind=line.kind_snapshot,
        description=line.description_snapshot,
        sku=line.sku_snapshot,
        quantity=line.quantity,
        unit_price=line.unit_price,
        discount_kind=line.discount_kind,
        discount_value=line.discount_value,
        discount_amount=line.discount_amount,
        tax_rate=line.tax_rate,
        net=line.line_net,
        tax=line.line_tax,
        total=line.line_total,
        price_origin=line.price_origin,
        **extra,
    )


@dataclass(frozen=True, slots=True)
class QuoteVersionView:
    id: UUID
    version_no: int
    status: str
    issued_at: datetime | None
    valid_until: date
    subtotal: Decimal
    discount_total: Decimal
    tax_total: Decimal
    total: Decimal
    terms: str
    has_pdf: bool
    lines: tuple[LineView, ...] = ()


@dataclass(frozen=True, slots=True)
class QuoteView:
    id: UUID
    version: int
    number: str
    customer_id: UUID
    status: str
    status_label: str
    lead_id: UUID | None
    accepted_at: datetime | None
    acceptance_note: str
    decline_reason: str
    created_at: datetime
    created_by: str
    current: QuoteVersionView
    versions: tuple[QuoteVersionView, ...] = ()


def _version(v: QuoteVersion, *, with_lines: bool) -> QuoteVersionView:
    return QuoteVersionView(
        id=v.pk,
        version_no=v.version_no,
        status=v.status,
        issued_at=v.issued_at,
        valid_until=v.valid_until,
        subtotal=v.subtotal,
        discount_total=v.discount_total,
        tax_total=v.tax_total,
        total=v.total,
        terms=v.terms,
        has_pdf=bool(v.pdf_id),
        lines=tuple(_line(line) for line in v.lines.all()) if with_lines else (),
    )


def _actor(user) -> str:
    return (user.get_full_name() or user.email) if user else "Système"


def _quote(q: Quote, *, full: bool) -> QuoteView:
    return QuoteView(
        id=q.pk,
        version=q.version,
        number=q.number,
        customer_id=q.customer_id,
        status=q.status,
        status_label=q.get_status_display(),
        lead_id=q.lead_id,
        accepted_at=q.accepted_at,
        acceptance_note=q.acceptance_note,
        decline_reason=q.decline_reason,
        created_at=q.created_at,
        created_by=_actor(q.created_by),
        current=_version(q.current_version, with_lines=full),
        versions=tuple(_version(v, with_lines=True) for v in q.versions.all()) if full else (),
    )


def quotes(
    *, status: str = "", customer_id: UUID | None = None, query: str = "", limit: int = 500
) -> list[QuoteView]:
    qs = Quote.objects.select_related("current_version", "created_by").order_by("-created_at")
    if status == "OPEN":
        qs = qs.filter(status__in=["DRAFT", "SENT", "ACCEPTED"])
    elif status:
        qs = qs.filter(status=status)
    if customer_id:
        qs = qs.filter(customer_id=customer_id)
    if query.strip():
        qs = qs.filter(number__icontains=query.strip())
    return [_quote(q, full=False) for q in qs[:limit]]


def quote(quote_id: UUID) -> QuoteView:
    return _quote(Quote.objects.select_related("current_version", "created_by").get(pk=quote_id), full=True)


def quote_pdf(version_id: UUID):
    return QuoteVersion.objects.select_related("pdf").get(pk=version_id).pdf


def history(model: str, object_id: UUID) -> list[dict]:
    """Historique des statuts (BO-04) : `quote`, `order`, `fulfillment` ou `return`."""
    from apps.sales import models as m

    holder = {
        "quote": m.QuoteStatusChange,
        "order": m.OrderStatusChange,
        "fulfillment": m.FulfillmentStatusChange,
        "return": m.CustomerReturnStatusChange,
    }[model]
    labels = {
        "quote": QuoteStatus,
        "order": OrderStatus,
        "fulfillment": FulfillmentStatus,
        "return": ReturnStatus,
    }[model]
    names = dict(labels.choices)
    return [
        {
            "from_status": names.get(h.from_status, h.from_status),
            "to_status": names.get(h.to_status, h.to_status),
            "actor": _actor(h.actor),
            "reason": h.reason,
            "at": h.created_at,
        }
        for h in holder.objects.filter(subject_id=object_id).select_related("actor").order_by("created_at")
    ]


# --- Commandes --------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class OrderView:
    id: UUID
    version: int
    number: str
    customer_id: UUID
    source: str
    source_label: str
    source_quote_id: UUID | None
    source_quote_number: str
    status: str
    status_label: str
    fulfillment_method: str
    fulfillment_method_label: str
    subtotal: Decimal
    discount_total: Decimal
    tax_total: Decimal
    total: Decimal
    notes: str
    cancel_reason: str
    confirmed_at: datetime | None
    created_at: datetime
    created_by: str
    billing_address: dict
    delivery_address: dict
    fulfillment_status: str
    lines: tuple[LineView, ...] = ()
    submitted_at: datetime | None = None
    cgv_version_id: UUID | None = None

    @property
    def fulfillment_status_label(self) -> str:
        return {"NOT_FULFILLED": "Non remise", "PARTIAL": "Remise en partie", "FULFILLED": "Remise"}[
            self.fulfillment_status
        ]

    @property
    def has_vehicle(self) -> bool:
        return any(line.kind == "VEHICLE" for line in self.lines)


def _fulfillment_status(ordered: int, delivered: int) -> str:
    if delivered <= 0:
        return "NOT_FULFILLED"
    return "FULFILLED" if delivered >= ordered else "PARTIAL"


def _order(o: Order, *, full: bool, ordered: int = 0, delivered: int = 0) -> OrderView:
    lines: tuple[LineView, ...] = ()
    if full:
        d, e, r = delivered_quantities(o.pk), planned_quantities(o.pk), returned_quantities(o.pk)
        lines = tuple(
            _line(
                line,
                allocation_id=line.allocation_id,
                unit_cost=line.unit_cost_snapshot,
                delivered=d.get(line.pk, 0),
                engaged=e.get(line.pk, 0),
                returned=r.get(line.pk, 0),
            )
            for line in o.lines.all()
        )
        ordered, delivered = sum(x.quantity for x in lines), sum(x.delivered for x in lines)
    qv = o.source_quote_version
    return OrderView(
        id=o.pk,
        version=o.version,
        number=o.number,
        customer_id=o.customer_id,
        source=o.source,
        source_label=o.get_source_display(),
        source_quote_id=qv.quote_id if qv else None,
        source_quote_number=qv.quote.number if qv else "",
        status=o.status,
        status_label=o.get_status_display(),
        fulfillment_method=o.fulfillment_method,
        fulfillment_method_label=o.get_fulfillment_method_display(),
        subtotal=o.subtotal,
        discount_total=o.discount_total,
        tax_total=o.tax_total,
        total=o.total,
        notes=o.notes,
        cancel_reason=o.cancel_reason,
        confirmed_at=o.confirmed_at,
        created_at=o.created_at,
        created_by=_actor(o.created_by),
        billing_address=o.billing_address_snapshot,
        delivery_address=o.delivery_address_snapshot,
        fulfillment_status=_fulfillment_status(ordered, delivered),
        lines=lines,
        submitted_at=o.submitted_at,
        cgv_version_id=o.cgv_version_id,
    )


def orders(
    *, status: str = "", customer_id: UUID | None = None, query: str = "", limit: int = 500
) -> list[OrderView]:
    """Liste avec statut d'exécution calculé en SQL (§9.4)."""
    from django.db.models import Q, Sum

    qs = (
        Order.objects.select_related("created_by", "source_quote_version__quote")
        .annotate(
            q_ordered=Sum("lines__quantity", distinct=False),
        )
        .order_by("-created_at")
    )
    if status == "OPEN":
        qs = qs.filter(status__in=["DRAFT", "SUBMITTED", "CONFIRMED"])
    elif status:
        qs = qs.filter(status=status)
    if customer_id:
        qs = qs.filter(customer_id=customer_id)
    if query.strip():
        qs = qs.filter(number__icontains=query.strip())
    items = list(qs[:limit])
    delivered = dict(
        OrderLine.objects.filter(order__in=items)
        .values("order_id")
        .annotate(
            d=Sum(
                "fulfillment_lines__quantity", filter=Q(fulfillment_lines__fulfillment__status="HANDED_OVER")
            )
        )
        .values_list("order_id", "d")
    )
    return [
        _order(o, full=False, ordered=o.q_ordered or 0, delivered=delivered.get(o.pk) or 0) for o in items
    ]


def order(order_id: UUID) -> OrderView:
    return _order(
        Order.objects.select_related("created_by", "source_quote_version__quote").get(pk=order_id), full=True
    )


def order_by_number(number: str, *, customer_id: UUID | None = None) -> OrderView | None:
    qs = Order.objects.filter(number=number)
    if customer_id:
        qs = qs.filter(customer_id=customer_id)
    o = qs.first()
    return order(o.pk) if o else None


def order_ids_for_customer(customer_id: UUID) -> list[UUID]:
    return list(Order.objects.filter(customer_id=customer_id).values_list("pk", flat=True))


def order_numbers(order_ids) -> dict[UUID, str]:
    return dict(Order.objects.filter(pk__in=list(order_ids)).values_list("pk", "number"))


def order_line_costs(order_line_ids) -> dict[UUID, Decimal | None]:
    return dict(OrderLine.objects.filter(pk__in=list(order_line_ids)).values_list("pk", "unit_cost_snapshot"))


# --- Exécutions et retours --------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class FulfillmentView:
    id: UUID
    number: str
    order_id: UUID
    order_number: str
    status: str
    status_label: str
    method_label: str
    planned_at: datetime | None
    handed_over_at: datetime | None
    handed_over_by: str
    recipient_name: str
    override_reason: str
    created_at: datetime
    lines: tuple[tuple[str, str, int], ...]  # (désignation, référence, quantité)


def fulfillment(fulfillment_id: UUID) -> FulfillmentView:
    items = fulfillments(ids=[fulfillment_id], limit=1)
    if not items:
        raise Fulfillment.DoesNotExist
    return items[0]


def fulfillments(
    *, order_id: UUID | None = None, status: str = "", limit: int = 300, ids=None
) -> list[FulfillmentView]:
    qs = Fulfillment.objects.select_related("order", "handed_over_by").prefetch_related("lines__order_line")
    if ids is not None:
        qs = qs.filter(pk__in=list(ids))
    if order_id:
        qs = qs.filter(order_id=order_id)
    if status == "OPEN":
        qs = qs.filter(status__in=["PLANNED", "READY"])
    elif status:
        qs = qs.filter(status=status)
    return [
        FulfillmentView(
            id=f.pk,
            number=f.number,
            order_id=f.order_id,
            order_number=f.order.number,
            status=f.status,
            status_label=f.get_status_display(),
            method_label=f.get_method_display(),
            planned_at=f.planned_at,
            handed_over_at=f.handed_over_at,
            handed_over_by=_actor(f.handed_over_by) if f.handed_over_by_id else "",
            recipient_name=f.recipient_name,
            override_reason=f.override_reason,
            created_at=f.created_at,
            lines=tuple(
                (fl.order_line.description_snapshot, fl.order_line.sku_snapshot, fl.quantity)
                for fl in f.lines.all()
            ),
        )
        for f in qs.order_by("-created_at")[:limit]
    ]


def order_progress(items: list[OrderView]) -> dict[UUID, OrderProgress]:
    """Suivi en étapes de chaque commande (statut lu par le client, frise de la gestion), en 3 requêtes."""
    from apps.sales.models import FulfillmentStatusChange, OrderStatusChange

    ids = [o.id for o in items]
    completed = dict(
        OrderStatusChange.objects.filter(subject_id__in=ids, to_status=OrderStatus.COMPLETED).values_list(
            "subject_id", "created_at"
        )
    )
    ready_at: dict[UUID, datetime] = {}
    for subject_id, at in FulfillmentStatusChange.objects.filter(
        subject__order_id__in=ids, to_status=FulfillmentStatus.READY
    ).values_list("subject_id", "created_at"):
        ready_at.setdefault(subject_id, at)
    facts: dict[UUID, list[FulfillmentFacts]] = {i: [] for i in ids}
    for f in Fulfillment.objects.filter(order_id__in=ids).only("pk", "order_id", "status", "handed_over_at"):
        facts[f.order_id].append(
            FulfillmentFacts(status=f.status, ready_at=ready_at.get(f.pk), handed_over_at=f.handed_over_at)
        )
    return {
        o.id: _order_progress(
            status=o.status,
            method=o.fulfillment_method,
            fulfillment_status=o.fulfillment_status,
            received_at=o.submitted_at or o.created_at,
            confirmed_at=o.confirmed_at,
            completed_at=completed.get(o.id),
            fulfillments=facts[o.id],
        )
        for o in items
    }


@dataclass(frozen=True, slots=True)
class ReturnView:
    id: UUID
    number: str
    order_id: UUID
    order_number: str
    reason: str
    reason_label: str
    status: str
    status_label: str
    requested_at: datetime
    withdrawal_deadline: date | None
    comment: str
    refusal_reason: str
    lines: tuple[tuple[UUID, str, int, str], ...]  # (ligne de commande, désignation, quantité, destination)


def customer_returns(*, order_id: UUID | None = None, status: str = "", limit: int = 300) -> list[ReturnView]:
    qs = CustomerReturn.objects.select_related("order").prefetch_related("lines__order_line")
    if order_id:
        qs = qs.filter(order_id=order_id)
    if status:
        qs = qs.filter(status=status)
    return [
        ReturnView(
            id=r.pk,
            number=r.number,
            order_id=r.order_id,
            order_number=r.order.number,
            reason=r.reason,
            reason_label=r.get_reason_display(),
            status=r.status,
            status_label=r.get_status_display(),
            requested_at=r.requested_at,
            withdrawal_deadline=r.withdrawal_deadline,
            comment=r.comment,
            refusal_reason=r.refusal_reason,
            lines=tuple(
                (
                    rl.order_line_id,
                    rl.order_line.description_snapshot,
                    rl.quantity,
                    rl.get_disposition_display(),
                )
                for rl in r.lines.all()
            ),
        )
        for r in qs.order_by("-created_at")[:limit]
    ]


def return_lines(return_id: UUID) -> list[tuple[UUID, int]]:
    """(ligne de commande, quantité) d'un retour : base de l'avoir (SAL-15)."""
    r = CustomerReturn.objects.get(pk=return_id)
    return [(rl.order_line_id, rl.quantity) for rl in r.lines.all()]


def return_order_id(return_id: UUID) -> UUID:
    return CustomerReturn.objects.values_list("order_id", flat=True).get(pk=return_id)


# --- Espace client (ACC-02, ACC-06) : uniquement les documents du client, par numéro ----------


def customer_quotes(customer_id: UUID) -> list[QuoteView]:
    """Devis envoyés au client : seules les versions figées lui sont montrées (SAL-03)."""
    qs = (
        Quote.objects.filter(customer_id=customer_id, versions__status=QuoteVersion.Status.FROZEN)
        .distinct()
        .select_related("current_version", "created_by")
        .order_by("-created_at")
    )
    out = []
    for q in qs:
        frozen = q.versions.filter(status=QuoteVersion.Status.FROZEN).order_by("-version_no").first()
        out.append(_quote_for_customer(q, frozen, full=False))
    return out


def _quote_for_customer(q: Quote, frozen: QuoteVersion, *, full: bool) -> QuoteView:
    view = _quote(q, full=False)
    versions = ()
    if full:
        versions = tuple(
            _version(v, with_lines=True)
            for v in q.versions.filter(status=QuoteVersion.Status.FROZEN).order_by("-version_no")
        )
    from dataclasses import replace

    status, label = view.status, view.status_label
    if status == QuoteStatus.DRAFT:  # nouvelle version en préparation : le client voit la précédente
        status, label = "REVISING", "En cours de révision"
    return replace(
        view, current=_version(frozen, with_lines=full), versions=versions, status=status, status_label=label
    )


def customer_quote(number: str, customer_id: UUID) -> QuoteView | None:
    q = (
        Quote.objects.select_related("current_version", "created_by")
        .filter(number=number, customer_id=customer_id)
        .first()
    )
    if q is None:
        return None
    frozen = q.versions.filter(status=QuoteVersion.Status.FROZEN).order_by("-version_no").first()
    return _quote_for_customer(q, frozen, full=True) if frozen else None


def customer_quote_pdf(number: str, version_no: int, customer_id: UUID):
    v = (
        QuoteVersion.objects.select_related("pdf")
        .filter(
            quote__number=number,
            quote__customer_id=customer_id,
            version_no=version_no,
            status=QuoteVersion.Status.FROZEN,
        )
        .first()
    )
    return v.pdf if v else None


def customer_orders(customer_id: UUID) -> list[OrderView]:
    return [o for o in orders(customer_id=customer_id) if o.status != OrderStatus.DRAFT]


def customer_order(number: str, customer_id: UUID) -> OrderView | None:
    o = Order.objects.filter(number=number, customer_id=customer_id).exclude(status=OrderStatus.DRAFT).first()
    return order(o.pk) if o else None


def customer_returns_for_order(order_id: UUID) -> list[ReturnView]:
    return customer_returns(order_id=order_id)


def open_counts() -> dict[str, int]:
    """Indicateurs du tableau de bord (BO-02)."""
    return {
        "quotes_sent": Quote.objects.filter(status="SENT").count(),
        "orders_to_confirm": Order.objects.filter(status__in=["DRAFT", "SUBMITTED"]).count(),
        "fulfillments_open": Fulfillment.objects.filter(status__in=["PLANNED", "READY"]).count(),
        "returns_open": CustomerReturn.objects.filter(status__in=["REQUESTED", "RECEIVED"]).count(),
    }


def choice_sets() -> dict[str, list[tuple[str, str]]]:
    return {
        "quote_status": list(QuoteStatus.choices),
        "order_status": list(OrderStatus.choices),
        "fulfillment_status": list(FulfillmentStatus.choices),
        "return_status": list(ReturnStatus.choices),
        "return_reason": list(CustomerReturn.Reason.choices),
        "disposition": [("RESTOCK", "Remise en vente"), ("SCRAP", "Rebut")],
        "discount_kind": [("", "Aucune"), ("PERCENT", "Pourcentage"), ("AMOUNT", "Montant (€)")],
        "order_source": [("COUNTER", "Comptoir"), ("PHONE", "Téléphone")],
    }


# --- Indicateurs (SPEC §9.6), lecture seule pour `reporting` ----------------------------------


def ordered_revenue(since: datetime, until: datetime) -> Decimal:
    """CA commandé HT : confirmations de la période − annulations après confirmation de la période."""
    from django.db.models import F, Sum

    from apps.sales.models import OrderStatusChange

    net = F("total") - F("tax_total")
    confirmed = Order.objects.filter(confirmed_at__gte=since, confirmed_at__lt=until).aggregate(v=Sum(net))[
        "v"
    ]
    cancelled_ids = OrderStatusChange.objects.filter(
        to_status=OrderStatus.CANCELLED,
        from_status=OrderStatus.CONFIRMED,
        created_at__gte=since,
        created_at__lt=until,
    ).values("subject_id")
    cancelled = Order.objects.filter(pk__in=cancelled_ids).aggregate(v=Sum(net))["v"]
    return (confirmed or ZERO) - (cancelled or ZERO)


def completed_orders_by_type(since: datetime, until: datetime) -> dict[str, int]:
    """Ventes terminées de la période, par type : VEHICLE, PART ou MIXED."""
    from apps.sales.models import OrderStatusChange

    ids = OrderStatusChange.objects.filter(
        to_status=OrderStatus.COMPLETED, created_at__gte=since, created_at__lt=until
    ).values_list("subject_id", flat=True)
    kinds: dict = {}
    for order_id, kind in OrderLine.objects.filter(order_id__in=list(ids)).values_list(
        "order_id", "kind_snapshot"
    ):
        kinds.setdefault(order_id, set()).add(kind)
    out = {"VEHICLE": 0, "PART": 0, "MIXED": 0}
    for found in kinds.values():
        out["MIXED" if len(found) > 1 else next(iter(found))] += 1
    return out


def quote_funnel(since: datetime, until: datetime) -> tuple[int, int]:
    """Cohorte des devis envoyés pour la première fois dans la période : (envoyés, acceptés depuis)."""
    from django.db.models import Min

    from apps.sales.models import QuoteStatusChange

    first_sent = (
        QuoteStatusChange.objects.filter(to_status=QuoteStatus.SENT)
        .values("subject_id")
        .annotate(at=Min("created_at"))
        .filter(at__gte=since, at__lt=until)
        .values_list("subject_id", flat=True)
    )
    cohort = list(first_sent)
    accepted = (
        QuoteStatusChange.objects.filter(subject_id__in=cohort, to_status=QuoteStatus.ACCEPTED)
        .values("subject_id")
        .distinct()
        .count()
    )
    return len(cohort), accepted


def pending_quotes_count(today: date) -> int:
    return Quote.objects.filter(status=QuoteStatus.SENT, current_version__valid_until__gte=today).count()


def order_totals(statuses: list[str]) -> dict[UUID, Decimal]:
    """Total TTC des commandes aux statuts donnés, par commande."""
    return dict(Order.objects.filter(status__in=statuses).values_list("id", "total"))


def open_orders_count() -> int:
    return Order.objects.filter(status__in=[OrderStatus.SUBMITTED, OrderStatus.CONFIRMED]).count()


def vehicle_handovers(since: datetime, until: datetime) -> list[tuple[UUID, datetime]]:
    """Véhicules remis dans la période : (produit, date de remise)."""
    from apps.sales.models import FulfillmentLine

    return list(
        FulfillmentLine.objects.filter(
            fulfillment__status=FulfillmentStatus.HANDED_OVER,
            fulfillment__handed_over_at__gte=since,
            fulfillment__handed_over_at__lt=until,
            order_line__kind_snapshot="VEHICLE",
        ).values_list("order_line__product_id", "fulfillment__handed_over_at")
    )


def sold_quantities(
    since: datetime, until: datetime, *, kind: str = "PART", limit: int = 20
) -> list[tuple[UUID, int]]:
    """Quantités remises par produit sur la période, retours déduits (pièces populaires)."""
    from django.db.models import Sum

    from apps.sales.models import CustomerReturnLine, FulfillmentLine

    sold = dict(
        FulfillmentLine.objects.filter(
            fulfillment__status=FulfillmentStatus.HANDED_OVER,
            fulfillment__handed_over_at__gte=since,
            fulfillment__handed_over_at__lt=until,
            order_line__kind_snapshot=kind,
        )
        .values("order_line__product_id")
        .annotate(q=Sum("quantity"))
        .values_list("order_line__product_id", "q")
    )
    returned = dict(
        CustomerReturnLine.objects.filter(
            customer_return__status__in=["RECEIVED", "CLOSED"],
            order_line__product_id__in=list(sold),
            customer_return__requested_at__gte=since,
        )
        .values("order_line__product_id")
        .annotate(q=Sum("quantity"))
        .values_list("order_line__product_id", "q")
    )
    net = {pid: q - (returned.get(pid) or 0) for pid, q in sold.items()}
    return sorted(((p, q) for p, q in net.items() if q > 0), key=lambda x: -x[1])[:limit]


__all__ = [
    "completed_orders_by_type",
    "open_orders_count",
    "order_totals",
    "ordered_revenue",
    "pending_quotes_count",
    "quote_funnel",
    "sold_quantities",
    "vehicle_handovers",
    "CartLineView",
    "CartView",
    "accept_my_quote",
    "add_to_cart",
    "cancel_my_order",
    "cart_count",
    "cart_view",
    "customer_order",
    "customer_orders",
    "customer_quote",
    "customer_quote_pdf",
    "customer_quotes",
    "customer_returns_for_order",
    "merge_session_cart",
    "order_id_for_holder",
    "purge_expired_carts",
    "reject_order",
    "request_withdrawal",
    "set_cart_quantity",
    "submit_online_order",
    "withdrawal_status",
    "FulfillmentView",
    "LineView",
    "OrderView",
    "QuoteVersionView",
    "QuoteView",
    "ReturnView",
    "cancel_fulfillment",
    "cancel_order",
    "choice_sets",
    "close_return",
    "confirm_order",
    "convert_quote",
    "create_order",
    "create_quote",
    "create_return",
    "customer_returns",
    "decline_quote",
    "delivered_quantities",
    "expire_quotes",
    "fulfillment",
    "fulfillments",
    "order_progress",
    "OrderProgress",
    "ProgressStep",
    "hand_over",
    "history",
    "mark_ready",
    "open_counts",
    "order",
    "order_by_number",
    "order_ids_for_customer",
    "order_line_costs",
    "order_numbers",
    "orders",
    "plan_fulfillment",
    "quote",
    "quote_pdf",
    "quotes",
    "receive_return",
    "record_acceptance",
    "refresh_completion",
    "return_order_id",
    "refuse_return",
    "register_billing_provider",
    "remove_order_line",
    "remove_quote_line",
    "return_lines",
    "returned_quantities",
    "revise_quote",
    "send_quote",
    "set_order_line",
    "set_quote_line",
    "update_order",
    "update_quote",
    "withdrawal_deadline",
]
