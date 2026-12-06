"""Façade publique du module `procurement` (SPEC §5.8)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from apps.procurement.domain.costing import allocate, split, unit_cost
from apps.procurement.domain.states import OrderStatus, ReceiptStatus
from apps.procurement.models import (
    CURRENCIES,
    DirectPurchase,
    GoodsReceipt,
    LandedCost,
    PurchaseOrder,
    Supplier,
    SupplierOffer,
    SupplierReturn,
)
from apps.procurement.services.hooks import register_used_goods_recorder
from apps.procurement.services.purchasing import (
    PAYMENT_METHODS,
    add_landed_cost,
    cancel_order,
    close_order,
    create_order,
    create_receipt,
    delete_offer,
    order_from_low_stock,
    post_receipt,
    preview_costs,
    received_quantities,
    record_direct_purchase,
    remove_landed_cost,
    remove_order_line,
    remove_receipt_line,
    return_to_supplier,
    returned_quantities,
    save_offer,
    save_supplier,
    send_order,
    set_order_line,
    set_receipt_line,
    update_order,
    update_receipt,
)

SupplierType = Supplier.Type
Availability = SupplierOffer.Availability
LandedKind = LandedCost.Kind
LandedMethod = LandedCost.Method
DirectKind = DirectPurchase.Kind
PAYMENT_LABELS = {
    "TRANSFER": "Virement",
    "CHECK": "Chèque",
    "CASH": "Espèces",
    "CARD": "Carte bancaire",
    "TRADE_IN": "Reprise (déduite d'une vente)",
    "OTHER": "Autre",
}


@dataclass(frozen=True, slots=True)
class SupplierView:
    id: UUID
    version: int
    party_id: UUID
    name: str
    email: str
    phone: str
    siret: str
    address: str
    supplier_type: str
    type_label: str
    payment_terms_days: int
    currency: str
    usual_lead_time_days: int | None
    is_active: bool
    notes: str


@dataclass(frozen=True, slots=True)
class OfferView:
    id: UUID
    supplier_id: UUID
    supplier_name: str
    product_id: UUID
    supplier_reference: str
    purchase_price: Decimal
    currency: str
    lead_time_days: int | None
    availability: str
    availability_label: str
    checked_at: date


@dataclass(frozen=True, slots=True)
class OrderLineView:
    id: UUID
    product_id: UUID
    supplier_reference: str
    quantity_ordered: int
    quantity_received: int
    unit_price: Decimal

    @property
    def remaining(self) -> int:
        return max(self.quantity_ordered - self.quantity_received, 0)

    @property
    def total(self) -> Decimal:
        return self.unit_price * self.quantity_ordered


@dataclass(frozen=True, slots=True)
class OrderView:
    id: UUID
    version: int
    number: str
    supplier_id: UUID
    supplier_name: str
    status: str
    status_label: str
    currency: str
    ordered_at: datetime | None
    expected_at: date | None
    notes: str
    close_reason: str
    has_pdf: bool
    created_at: datetime
    lines: tuple[OrderLineView, ...] = ()

    @property
    def total(self) -> Decimal:
        return sum((line.total for line in self.lines), Decimal("0"))


@dataclass(frozen=True, slots=True)
class ReceiptLineView:
    id: UUID
    product_id: UUID
    purchase_order_line_id: UUID | None
    quantity: int
    quantity_returned: int
    unit_price: Decimal
    identification: str
    allocated_landed_cost: Decimal
    unit_cost: Decimal | None
    register_entry_id: UUID | None


@dataclass(frozen=True, slots=True)
class LandedCostView:
    id: UUID
    kind: str
    kind_label: str
    label: str
    amount: Decimal
    method: str
    method_label: str
    has_file: bool


@dataclass(frozen=True, slots=True)
class ReceiptView:
    id: UUID
    version: int
    number: str
    status: str
    status_label: str
    supplier_id: UUID | None
    seller_name: str
    purchase_order_id: UUID | None
    purchase_order_number: str
    received_at: date
    currency: str
    exchange_rate: Decimal
    payment_method: str
    payment_label: str
    supplier_document: str
    posted_at: datetime | None
    is_direct_purchase: bool
    lines: tuple[ReceiptLineView, ...] = ()
    landed_costs: tuple[LandedCostView, ...] = ()

    @property
    def landed_total(self) -> Decimal:
        return sum((c.amount for c in self.landed_costs), Decimal("0"))

    @property
    def goods_total(self) -> Decimal:
        return sum(
            (line.unit_price * line.quantity * self.exchange_rate for line in self.lines), Decimal("0")
        ).quantize(Decimal("0.01"))


@dataclass(frozen=True, slots=True)
class DirectPurchaseView:
    id: UUID
    kind_label: str
    purchased_at: date
    seller_name: str
    product_id: UUID
    price: Decimal
    payment_label: str
    receipt_id: UUID
    receipt_number: str
    registered: bool


@dataclass(frozen=True, slots=True)
class ReturnView:
    id: UUID
    number: str
    receipt_id: UUID
    receipt_number: str
    supplier_name: str
    returned_at: date
    reason: str
    lines: tuple[tuple[UUID, int, Decimal], ...]


def _supplier(s: Supplier) -> SupplierView:
    p = s.party
    return SupplierView(
        id=s.pk,
        version=s.version,
        party_id=p.pk,
        name=p.display_name,
        email=p.email,
        phone=p.phone,
        siret=p.siret or "",
        address=s.address,
        supplier_type=s.supplier_type,
        type_label=s.get_supplier_type_display(),
        payment_terms_days=s.payment_terms_days,
        currency=s.currency,
        usual_lead_time_days=s.usual_lead_time_days,
        is_active=s.is_active,
        notes=s.notes,
    )


def suppliers(*, active_only: bool = False, query: str = "") -> list[SupplierView]:
    qs = Supplier.objects.select_related("party").order_by("party__company_name")
    if active_only:
        qs = qs.filter(is_active=True)
    if query.strip():
        qs = qs.filter(party__company_name__icontains=query.strip())
    return [_supplier(s) for s in qs]


def supplier(supplier_id: UUID) -> SupplierView:
    return _supplier(Supplier.objects.select_related("party").get(pk=supplier_id))


def _offer(o: SupplierOffer) -> OfferView:
    return OfferView(
        id=o.pk,
        supplier_id=o.supplier_id,
        supplier_name=o.supplier.party.display_name,
        product_id=o.product_id,
        supplier_reference=o.supplier_reference,
        purchase_price=o.purchase_price,
        currency=o.currency,
        lead_time_days=o.lead_time_days,
        availability=o.availability,
        availability_label=o.get_availability_display(),
        checked_at=o.checked_at,
    )


def offers(*, supplier_id: UUID | None = None, product_id: UUID | None = None) -> list[OfferView]:
    qs = SupplierOffer.objects.select_related("supplier__party")
    if supplier_id:
        qs = qs.filter(supplier_id=supplier_id)
    if product_id:
        qs = qs.filter(product_id=product_id)
    return [_offer(o) for o in qs.order_by("purchase_price")]


def _order(o: PurchaseOrder, *, with_lines: bool) -> OrderView:
    lines: tuple[OrderLineView, ...] = ()
    if with_lines:
        received = received_quantities(o)
        lines = tuple(
            OrderLineView(
                id=line.pk,
                product_id=line.product_id,
                supplier_reference=line.supplier_reference,
                quantity_ordered=line.quantity_ordered,
                quantity_received=received.get(line.pk, 0),
                unit_price=line.unit_price,
            )
            for line in o.lines.all()
        )
    return OrderView(
        id=o.pk,
        version=o.version,
        number=o.number or "",
        supplier_id=o.supplier_id,
        supplier_name=o.supplier.party.display_name,
        status=o.status,
        status_label=o.get_status_display(),
        currency=o.currency,
        ordered_at=o.ordered_at,
        expected_at=o.expected_at,
        notes=o.notes,
        close_reason=o.close_reason,
        has_pdf=bool(o.pdf_id),
        created_at=o.created_at,
        lines=lines,
    )


def orders(*, status: str = "", supplier_id: UUID | None = None, limit: int = 500) -> list[OrderView]:
    qs = PurchaseOrder.objects.select_related("supplier__party")
    if status == "OPEN":
        qs = qs.filter(status__in=[OrderStatus.DRAFT, OrderStatus.SENT, OrderStatus.PARTIALLY_RECEIVED])
    elif status:
        qs = qs.filter(status=status)
    if supplier_id:
        qs = qs.filter(supplier_id=supplier_id)
    return [_order(o, with_lines=False) for o in qs[:limit]]


def order(order_id: UUID) -> OrderView:
    return _order(PurchaseOrder.objects.select_related("supplier__party").get(pk=order_id), with_lines=True)


def order_history(order_id: UUID) -> list:
    return list(PurchaseOrder.objects.get(pk=order_id).status_changes.select_related("actor").all())


def order_pdf(order_id: UUID):
    """Fichier stocké du bon de commande (compartiment privé) ; l'appelant vérifie la permission."""
    return PurchaseOrder.objects.select_related("pdf").get(pk=order_id).pdf


def _receipt(r: GoodsReceipt, *, with_lines: bool) -> ReceiptView:
    lines: tuple[ReceiptLineView, ...] = ()
    landed: tuple[LandedCostView, ...] = ()
    if with_lines:
        returned = returned_quantities(r)
        lines = tuple(
            ReceiptLineView(
                id=line.pk,
                product_id=line.product_id,
                purchase_order_line_id=line.purchase_order_line_id,
                quantity=line.quantity,
                quantity_returned=returned.get(line.pk, 0),
                unit_price=line.unit_price,
                identification=line.identification,
                allocated_landed_cost=line.allocated_landed_cost,
                unit_cost=line.unit_cost,
                register_entry_id=line.register_entry_id,
            )
            for line in r.lines.all()
        )
        landed = tuple(
            LandedCostView(
                id=c.pk,
                kind=c.kind,
                kind_label=c.get_kind_display(),
                label=c.label,
                amount=c.amount,
                method=c.allocation_method,
                method_label=c.get_allocation_method_display(),
                has_file=bool(c.supporting_file_id),
            )
            for c in r.landed_costs.all()
        )
    return ReceiptView(
        id=r.pk,
        version=r.version,
        number=r.number or "",
        status=r.status,
        status_label=r.get_status_display(),
        supplier_id=r.supplier_id,
        seller_name=r.party.display_name,
        purchase_order_id=r.purchase_order_id,
        purchase_order_number=(r.purchase_order.number or "") if r.purchase_order_id else "",
        received_at=r.received_at,
        currency=r.currency,
        exchange_rate=r.exchange_rate,
        payment_method=r.payment_method,
        payment_label=PAYMENT_LABELS.get(r.payment_method, r.payment_method),
        supplier_document=r.supplier_document,
        posted_at=r.posted_at,
        is_direct_purchase=hasattr(r, "direct_purchase"),
        lines=lines,
        landed_costs=landed,
    )


def _receipts_qs():
    return GoodsReceipt.objects.select_related("party", "purchase_order", "direct_purchase")


def receipts(
    *, status: str = "", purchase_order_id: UUID | None = None, limit: int = 500
) -> list[ReceiptView]:
    qs = _receipts_qs()
    if status:
        qs = qs.filter(status=status)
    if purchase_order_id:
        qs = qs.filter(purchase_order_id=purchase_order_id)
    return [_receipt(r, with_lines=False) for r in qs[:limit]]


def receipt(receipt_id: UUID) -> ReceiptView:
    return _receipt(_receipts_qs().get(pk=receipt_id), with_lines=True)


def receipt_cost_preview(receipt_id: UUID) -> dict[UUID, tuple[Decimal, Decimal]]:
    return preview_costs(GoodsReceipt.objects.get(pk=receipt_id))


def direct_purchases(limit: int = 300) -> list[DirectPurchaseView]:
    qs = DirectPurchase.objects.select_related("seller", "receipt").order_by("-purchased_at", "-created_at")[
        :limit
    ]
    return [
        DirectPurchaseView(
            id=d.pk,
            kind_label=d.get_kind_display(),
            purchased_at=d.purchased_at,
            seller_name=d.seller.display_name,
            product_id=d.product_id,
            price=d.price,
            payment_label=PAYMENT_LABELS.get(d.payment_method, d.payment_method),
            receipt_id=d.receipt_id,
            receipt_number=d.receipt.number or "",
            registered=bool(d.register_entry_id),
        )
        for d in qs
    ]


def supplier_returns(*, receipt_id: UUID | None = None, limit: int = 300) -> list[ReturnView]:
    qs = (
        SupplierReturn.objects.select_related("receipt__party")
        .prefetch_related("lines")
        .order_by("-returned_at", "-created_at")
    )
    if receipt_id:
        qs = qs.filter(receipt_id=receipt_id)
    return [
        ReturnView(
            id=r.pk,
            number=r.number,
            receipt_id=r.receipt_id,
            receipt_number=r.receipt.number or "",
            supplier_name=r.receipt.party.display_name,
            returned_at=r.returned_at,
            reason=r.reason,
            lines=tuple((line.product_id, line.quantity, line.unit_cost) for line in r.lines.all()),
        )
        for r in qs[:limit]
    ]


def open_orders_count() -> int:
    return PurchaseOrder.objects.filter(status__in=[OrderStatus.SENT, OrderStatus.PARTIALLY_RECEIVED]).count()


def draft_receipts_count() -> int:
    return GoodsReceipt.objects.filter(status=ReceiptStatus.DRAFT).count()


def choice_sets() -> dict[str, list[tuple[str, str]]]:
    return {
        "currency": list(CURRENCIES),
        "supplier_type": list(Supplier.Type.choices),
        "availability": list(SupplierOffer.Availability.choices),
        "landed_kind": list(LandedCost.Kind.choices),
        "landed_method": list(LandedCost.Method.choices),
        "direct_kind": list(DirectPurchase.Kind.choices),
        "payment": [
            (k, PAYMENT_LABELS[k]) for k in ("TRANSFER", "CHECK", "CASH", "CARD", "TRADE_IN", "OTHER")
        ],
        "order_status": list(OrderStatus.choices),
    }


__all__ = [
    "PAYMENT_LABELS",
    "PAYMENT_METHODS",
    "Availability",
    "DirectKind",
    "DirectPurchaseView",
    "LandedCostView",
    "LandedKind",
    "LandedMethod",
    "OfferView",
    "OrderLineView",
    "OrderStatus",
    "OrderView",
    "ReceiptLineView",
    "ReceiptStatus",
    "ReceiptView",
    "ReturnView",
    "SupplierType",
    "SupplierView",
    "add_landed_cost",
    "allocate",
    "cancel_order",
    "choice_sets",
    "close_order",
    "create_order",
    "create_receipt",
    "delete_offer",
    "direct_purchases",
    "draft_receipts_count",
    "offers",
    "open_orders_count",
    "order",
    "order_from_low_stock",
    "order_history",
    "order_pdf",
    "orders",
    "post_receipt",
    "receipt",
    "receipt_cost_preview",
    "receipts",
    "record_direct_purchase",
    "register_used_goods_recorder",
    "remove_landed_cost",
    "remove_order_line",
    "remove_receipt_line",
    "return_to_supplier",
    "save_offer",
    "save_supplier",
    "send_order",
    "set_order_line",
    "set_receipt_line",
    "split",
    "supplier",
    "supplier_returns",
    "suppliers",
    "unit_cost",
    "update_order",
    "update_receipt",
]
