"""Cas d'usage des achats (SPEC §5.8 PRC-01 à PRC-09, §7.9, §7.10, §9.2)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from uuid import UUID

from django.db.models import Sum

from apps.catalog import api as catalog
from apps.core import time
from apps.core.errors import BusinessRuleViolation
from apps.core.sequences import next_number
from apps.core.usecase import UseCaseContext, use_case
from apps.inventory import api as inventory
from apps.parties import api as parties
from apps.parts import api as parts
from apps.procurement.domain import costing
from apps.procurement.domain.states import OrderStatus, ReceiptStatus
from apps.procurement.events import PurchaseOrderSent, ReceiptPosted
from apps.procurement.models import (
    CURRENCIES,
    DirectPurchase,
    GoodsReceipt,
    GoodsReceiptLine,
    LandedCost,
    PurchaseOrder,
    PurchaseOrderLine,
    Supplier,
    SupplierOffer,
    SupplierReturn,
    SupplierReturnLine,
)
from apps.procurement.services.hooks import record_used_goods

CURRENCY_CODES = {c for c, _ in CURRENCIES}
PAYMENT_METHODS = {"TRANSFER", "CHECK", "CASH", "CARD", "TRADE_IN", "OTHER"}


# --- Fournisseurs et offres (PRC-01, PRC-02) -------------------------------------------------


@use_case(permission="procurement.manage_suppliers", audit="procurement.supplier.save")
def save_supplier(
    ctx: UseCaseContext,
    *,
    supplier_id: UUID | None = None,
    expected_version: int | None = None,
    company_name: str,
    siret: str = "",
    email: str = "",
    phone: str = "",
    address: str = "",
    supplier_type: str = "DISTRIBUTOR",
    payment_terms_days: int = 30,
    currency: str = "EUR",
    usual_lead_time_days: int | None = None,
    is_active: bool = True,
    notes: str = "",
) -> Supplier:
    if currency not in CURRENCY_CODES:
        raise BusinessRuleViolation("currency", "Devise non prise en charge.", field="currency")
    if supplier_type not in Supplier.Type.values:
        raise BusinessRuleViolation("supplier_type", "Type de fournisseur inconnu.", field="supplier_type")
    values = {
        "supplier_type": supplier_type,
        "address": address.strip()[:300],
        "payment_terms_days": payment_terms_days,
        "currency": currency,
        "usual_lead_time_days": usual_lead_time_days,
        "is_active": is_active,
        "notes": notes.strip(),
    }
    if supplier_id is None:
        party, _ = parties.create_organization(
            company_name=company_name, siret=siret, email=email, phone=phone
        )
        if Supplier.objects.filter(party_id=party.id).exists():
            raise BusinessRuleViolation("supplier_exists", f"{party.display_name} est déjà un fournisseur.")
        supplier = Supplier.objects.create(party_id=party.id, **values)
    else:
        supplier = Supplier.objects.select_for_update().get(pk=supplier_id)
        parties.update_organization(
            supplier.party_id, company_name=company_name, siret=siret, email=email, phone=phone
        )
        for k, v in values.items():
            setattr(supplier, k, v)
        supplier.save_versioned(expected_version=expected_version or 0, update_fields=list(values))
    ctx.audit(supplier, **{k: str(v) for k, v in values.items()})
    return supplier


@use_case(permission="procurement.manage_suppliers", audit="procurement.offer.save")
def save_offer(
    ctx: UseCaseContext,
    *,
    offer_id: UUID | None = None,
    supplier_id: UUID,
    product_id: UUID,
    supplier_reference: str,
    purchase_price: Decimal,
    currency: str = "EUR",
    lead_time_days: int | None = None,
    availability: str = "UNKNOWN",
    checked_at: date | None = None,
) -> SupplierOffer:
    if purchase_price < 0:
        raise BusinessRuleViolation("purchase_price", "Prix invalide.", field="purchase_price")
    if currency not in CURRENCY_CODES:
        raise BusinessRuleViolation("currency", "Devise non prise en charge.", field="currency")
    ref = supplier_reference.strip()[:60]
    if not ref:
        raise BusinessRuleViolation(
            "supplier_reference", "La référence fournisseur est obligatoire.", field="supplier_reference"
        )
    values = {
        "supplier_id": supplier_id,
        "product_id": product_id,
        "supplier_reference": ref,
        "purchase_price": purchase_price,
        "currency": currency,
        "lead_time_days": lead_time_days,
        "availability": availability,
        "checked_at": checked_at or time.business_date(),
    }
    duplicate = SupplierOffer.objects.filter(
        supplier_id=supplier_id, product_id=product_id, supplier_reference=ref
    )
    if offer_id:
        duplicate = duplicate.exclude(pk=offer_id)
    if duplicate.exists():
        raise BusinessRuleViolation(
            "offer_duplicate", "Cette offre existe déjà pour ce fournisseur.", field="supplier_reference"
        )
    if offer_id:
        offer = SupplierOffer.objects.select_for_update().get(pk=offer_id, supplier_id=supplier_id)
        for k, v in values.items():
            setattr(offer, k, v)
        offer.save()
    else:
        offer = SupplierOffer.objects.create(**values)
    ctx.audit(offer, supplier_reference=ref, purchase_price=str(purchase_price), currency=currency)
    return offer


@use_case(permission="procurement.manage_suppliers", audit="procurement.offer.delete")
def delete_offer(ctx: UseCaseContext, *, offer_id: UUID) -> None:
    offer = SupplierOffer.objects.get(pk=offer_id)
    ctx.audit(offer, supplier_reference=offer.supplier_reference)
    offer.delete()


# --- Commandes fournisseurs (§7.9) -----------------------------------------------------------


def _draft_order(order_id: UUID) -> PurchaseOrder:
    order = PurchaseOrder.objects.select_for_update().get(pk=order_id)
    if order.status != OrderStatus.DRAFT:
        raise BusinessRuleViolation("order_not_draft", "Seule une commande en brouillon se modifie.")
    return order


@use_case(permission="procurement.manage_orders", audit="procurement.order.create")
def create_order(
    ctx: UseCaseContext,
    *,
    supplier_id: UUID,
    expected_at: date | None = None,
    notes: str = "",
    lines: list[tuple[UUID, int, Decimal]] | None = None,
) -> PurchaseOrder:
    supplier = Supplier.objects.get(pk=supplier_id)
    if not supplier.is_active:
        raise BusinessRuleViolation("supplier_inactive", "Ce fournisseur est inactif.")
    order = PurchaseOrder.objects.create(
        supplier=supplier,
        currency=supplier.currency,
        expected_at=expected_at,
        notes=notes.strip(),
        created_by=ctx.actor,
    )
    for product_id, quantity, unit_price in lines or []:
        _set_line(order, product_id, quantity, unit_price)
    ctx.audit(order, supplier=str(supplier.pk), lines=len(lines or []))
    return order


def _set_line(
    order: PurchaseOrder, product_id: UUID, quantity: int, unit_price: Decimal
) -> PurchaseOrderLine:
    if quantity <= 0:
        raise BusinessRuleViolation("quantity", "La quantité doit être positive.", field="quantity")
    if unit_price < 0:
        raise BusinessRuleViolation("unit_price", "Prix invalide.", field="unit_price")
    offer = (
        SupplierOffer.objects.filter(supplier_id=order.supplier_id, product_id=product_id)
        .order_by("purchase_price")
        .first()
    )
    line, _ = PurchaseOrderLine.objects.update_or_create(
        purchase_order=order,
        product_id=product_id,
        defaults={
            "quantity_ordered": quantity,
            "unit_price": unit_price,
            "supplier_reference": offer.supplier_reference if offer else "",
        },
    )
    return line


@use_case(permission="procurement.manage_orders", audit="procurement.order.update")
def update_order(
    ctx: UseCaseContext, *, order_id: UUID, expected_version: int, expected_at: date | None, notes: str
) -> PurchaseOrder:
    order = _draft_order(order_id)
    order.expected_at, order.notes = expected_at, notes.strip()
    order.save_versioned(expected_version=expected_version, update_fields=["expected_at", "notes"])
    ctx.audit(order, expected_at=str(expected_at or ""))
    return order


@use_case(permission="procurement.manage_orders", audit="procurement.order.line")
def set_order_line(
    ctx: UseCaseContext, *, order_id: UUID, product_id: UUID, quantity: int, unit_price: Decimal
) -> PurchaseOrderLine:
    order = _draft_order(order_id)
    line = _set_line(order, product_id, quantity, unit_price)
    ctx.audit(order, product=str(product_id), quantity=quantity, unit_price=str(unit_price))
    return line


@use_case(permission="procurement.manage_orders", audit="procurement.order.line_remove")
def remove_order_line(ctx: UseCaseContext, *, order_id: UUID, line_id: UUID) -> None:
    order = _draft_order(order_id)
    line = order.lines.get(pk=line_id)
    ctx.audit(order, removed_product=str(line.product_id))
    line.delete()


@use_case(permission="procurement.manage_orders", audit="procurement.order.from_alerts")
def order_from_low_stock(ctx: UseCaseContext, *, supplier_id: UUID) -> PurchaseOrder | None:
    """PRC-03 : brouillon de commande pour les articles sous le seuil que ce fournisseur propose.
    Quantité proposée : de quoi revenir au double du seuil."""
    offers = {
        o.product_id: o
        for o in SupplierOffer.objects.filter(supplier_id=supplier_id)
        .exclude(availability="UNAVAILABLE")
        .order_by("-purchase_price")
    }
    lines = []
    for a in inventory.low_stock(limit=500):
        offer = offers.get(a.product_id)
        if offer is None:
            continue
        quantity = max(a.minimum_quantity * 2 - a.available, 1)
        lines.append((a.product_id, quantity, offer.purchase_price))
    if not lines:
        return None
    supplier = Supplier.objects.get(pk=supplier_id)
    order = PurchaseOrder.objects.create(
        supplier=supplier,
        currency=supplier.currency,
        notes="Générée depuis les alertes de seuil.",
        created_by=ctx.actor,
    )
    for product_id, quantity, price in lines:
        _set_line(order, product_id, quantity, price)
    ctx.audit(order, supplier=str(supplier_id), lines=len(lines), source="low_stock")
    return order


@use_case(permission="procurement.send_po", audit="procurement.order.send")
def send_order(ctx: UseCaseContext, *, order_id: UUID) -> PurchaseOrder:
    """Numéro définitif, bon de commande PDF scellé (ARCHITECTURE §5.8), puis statut « Envoyée »."""
    from apps.core import api as core
    from apps.core.files import CleanFile, store_file
    from apps.core.pdf import render_pdf

    order = _draft_order(order_id)
    if not order.lines.exists():
        raise BusinessRuleViolation("order_empty", "Ajoutez au moins une ligne avant l'envoi.")
    now = time.now()
    year = time.business_year(now)
    order.number = f"BCF-{year}-{next_number('purchase_order', str(year)):05d}"
    order.ordered_at = now
    products = catalog.products_by_ids([line.product_id for line in order.lines.all()], with_images=False)
    lines = [
        (
            line,
            products.get(line.product_id),
            (line.unit_price * line.quantity_ordered).quantize(Decimal("0.01")),
        )
        for line in order.lines.all()
    ]
    total = sum((t for _, _, t in lines), Decimal("0"))
    pdf = render_pdf(
        "procurement/pdf/purchase_order.html",
        {
            "order": order,
            "lines": lines,
            "total": total,
            "supplier": order.supplier,
            "party": parties.get_party(order.supplier.party_id),
            "business": core.business_info(),
        },
    )
    stored = store_file(
        CleanFile(content=pdf.content, mime_type="application/pdf", sha256=pdf.sha256),
        bucket="private",
        owner_module="procurement",
        original_name=f"{order.number}.pdf",
        prefix="purchase-orders",
    )
    order.pdf = stored
    order.save(update_fields=["number", "ordered_at", "pdf", "updated_at"])
    order.transition_to(OrderStatus.SENT, ctx=ctx)
    ctx.emit(PurchaseOrderSent(order_id=order.pk, number=order.number, supplier_id=order.supplier_id))
    ctx.audit(order, number=order.number, pdf_sha256=pdf.sha256)
    return order


@use_case(permission="procurement.send_po", audit="procurement.order.cancel")
def cancel_order(ctx: UseCaseContext, *, order_id: UUID, reason: str) -> PurchaseOrder:
    order = PurchaseOrder.objects.select_for_update().get(pk=order_id)
    if not reason.strip():
        raise BusinessRuleViolation("reason", "Indiquez le motif d'annulation.", field="reason")
    order.transition_to(OrderStatus.CANCELLED, ctx=ctx, reason=reason.strip())
    ctx.audit(order, reason=reason.strip())
    return order


@use_case(permission="procurement.close_po", audit="procurement.order.close")
def close_order(ctx: UseCaseContext, *, order_id: UUID, reason: str = "") -> PurchaseOrder:
    order = PurchaseOrder.objects.select_for_update().get(pk=order_id)
    order.close_reason = reason.strip()[:300]
    order.save(update_fields=["close_reason", "updated_at"])
    order.transition_to(OrderStatus.CLOSED, ctx=ctx, reason=order.close_reason)
    ctx.audit(order, reason=order.close_reason)
    return order


def received_quantities(order: PurchaseOrder) -> dict[UUID, int]:
    rows = (
        GoodsReceiptLine.objects.filter(
            purchase_order_line__purchase_order=order, receipt__status=ReceiptStatus.POSTED
        )
        .values("purchase_order_line_id")
        .annotate(q=Sum("quantity"))
    )
    return {r["purchase_order_line_id"]: r["q"] for r in rows}


def _refresh_order_status(ctx: UseCaseContext, order: PurchaseOrder) -> None:
    received = received_quantities(order)
    lines = list(order.lines.all())
    complete = all(received.get(line.pk, 0) >= line.quantity_ordered for line in lines)
    if complete:
        order.transition_to(OrderStatus.RECEIVED, ctx=ctx, reason="Tout est reçu.")
    elif order.status == OrderStatus.SENT:
        order.transition_to(OrderStatus.PARTIALLY_RECEIVED, ctx=ctx, reason="Réception partielle.")


# --- Réceptions (§7.10, PRC-04 à PRC-07) -----------------------------------------------------


def _draft_receipt(receipt_id: UUID) -> GoodsReceipt:
    receipt = GoodsReceipt.objects.select_for_update().get(pk=receipt_id)
    if receipt.status != ReceiptStatus.DRAFT:
        raise BusinessRuleViolation("receipt_posted", "Réception validée : elle est figée (PRC-07).")
    return receipt


def _check_currency(currency: str, exchange_rate: Decimal) -> Decimal:
    if currency not in CURRENCY_CODES:
        raise BusinessRuleViolation("currency", "Devise non prise en charge.", field="currency")
    if currency == "EUR":
        return Decimal("1")
    if exchange_rate is None or exchange_rate <= 0:
        raise BusinessRuleViolation(
            "exchange_rate", "Indiquez le taux de change utilisé (PRC-05).", field="exchange_rate"
        )
    return exchange_rate


@use_case(permission="procurement.post_receipt", audit="procurement.receipt.create")
def create_receipt(
    ctx: UseCaseContext,
    *,
    supplier_id: UUID | None = None,
    purchase_order_id: UUID | None = None,
    received_at: date | None = None,
    exchange_rate: Decimal | None = None,
    supplier_document: str = "",
    payment_method: str = "TRANSFER",
) -> GoodsReceipt:
    """Brouillon de réception. Depuis une commande, les lignes reprennent le reste à recevoir."""
    order = None
    if purchase_order_id:
        order = PurchaseOrder.objects.select_for_update().get(pk=purchase_order_id)
        if order.status not in (OrderStatus.SENT, OrderStatus.PARTIALLY_RECEIVED):
            raise BusinessRuleViolation(
                "order_not_receivable", "Seule une commande envoyée peut être réceptionnée."
            )
        supplier = order.supplier
    elif supplier_id:
        supplier = Supplier.objects.get(pk=supplier_id)
    else:
        raise BusinessRuleViolation(
            "supplier", "Choisissez un fournisseur ou une commande.", field="supplier_id"
        )
    if payment_method not in PAYMENT_METHODS:
        raise BusinessRuleViolation("payment_method", "Mode de règlement inconnu.", field="payment_method")
    currency = order.currency if order else supplier.currency
    receipt = GoodsReceipt.objects.create(
        purchase_order=order,
        supplier=supplier,
        party_id=supplier.party_id,
        received_at=received_at or time.business_date(),
        currency=currency,
        exchange_rate=_check_currency(currency, exchange_rate if currency != "EUR" else Decimal("1")),
        supplier_document=supplier_document.strip()[:60],
        payment_method=payment_method,
        received_by=ctx.actor,
    )
    if order:
        received = received_quantities(order)
        for line in order.lines.all():
            remaining = line.quantity_ordered - received.get(line.pk, 0)
            if remaining > 0:
                GoodsReceiptLine.objects.create(
                    receipt=receipt,
                    purchase_order_line=line,
                    product_id=line.product_id,
                    quantity=remaining,
                    unit_price=line.unit_price,
                )
    ctx.audit(receipt, purchase_order=order.number if order else "", supplier=str(supplier.pk))
    return receipt


@use_case(permission="procurement.post_receipt", audit="procurement.receipt.update")
def update_receipt(
    ctx: UseCaseContext,
    *,
    receipt_id: UUID,
    expected_version: int,
    received_at: date,
    exchange_rate: Decimal | None,
    supplier_document: str,
    payment_method: str,
) -> GoodsReceipt:
    receipt = _draft_receipt(receipt_id)
    if payment_method not in PAYMENT_METHODS:
        raise BusinessRuleViolation("payment_method", "Mode de règlement inconnu.", field="payment_method")
    receipt.received_at = received_at
    receipt.exchange_rate = _check_currency(receipt.currency, exchange_rate)
    receipt.supplier_document = supplier_document.strip()[:60]
    receipt.payment_method = payment_method
    receipt.save_versioned(
        expected_version=expected_version,
        update_fields=["received_at", "exchange_rate", "supplier_document", "payment_method"],
    )
    ctx.audit(receipt, exchange_rate=str(receipt.exchange_rate), received_at=str(received_at))
    return receipt


@use_case(permission="procurement.post_receipt", audit="procurement.receipt.line")
def set_receipt_line(
    ctx: UseCaseContext,
    *,
    receipt_id: UUID,
    line_id: UUID | None = None,
    product_id: UUID | None = None,
    quantity: int,
    unit_price: Decimal | None = None,
    identification: str = "",
) -> GoodsReceiptLine:
    """Quantités réellement reçues (BR-23). Le prix n'est saisi que par qui voit les coûts (SPEC §11)."""
    receipt = _draft_receipt(receipt_id)
    if quantity <= 0:
        raise BusinessRuleViolation("quantity", "La quantité reçue doit être positive.", field="quantity")
    can_price = ctx.has_perm("catalog.view_costs")
    if line_id:
        line = receipt.lines.get(pk=line_id)
        line.quantity = quantity
        if unit_price is not None and can_price:
            line.unit_price = unit_price
        line.identification = identification.strip()[:60]
        line.save(update_fields=["quantity", "unit_price", "identification", "updated_at"])
    else:
        if product_id is None:
            raise BusinessRuleViolation("product", "Choisissez le produit reçu.", field="product_id")
        if not can_price or unit_price is None:
            raise BusinessRuleViolation(
                "unit_price",
                "Le prix d'achat est obligatoire pour une ligne hors commande.",
                field="unit_price",
            )
        if unit_price < 0:
            raise BusinessRuleViolation("unit_price", "Prix invalide.", field="unit_price")
        line = GoodsReceiptLine.objects.create(
            receipt=receipt,
            product_id=product_id,
            quantity=quantity,
            unit_price=unit_price,
            identification=identification.strip()[:60],
        )
    ctx.audit(receipt, line=str(line.pk), quantity=quantity)
    return line


@use_case(permission="procurement.post_receipt", audit="procurement.receipt.line_remove")
def remove_receipt_line(ctx: UseCaseContext, *, receipt_id: UUID, line_id: UUID) -> None:
    receipt = _draft_receipt(receipt_id)
    line = receipt.lines.get(pk=line_id)
    ctx.audit(receipt, removed_product=str(line.product_id))
    line.delete()


@use_case(permission="procurement.manage_landed_costs", audit="procurement.landed_cost.add")
def add_landed_cost(
    ctx: UseCaseContext,
    *,
    receipt_id: UUID,
    kind: str,
    amount: Decimal,
    allocation_method: str = "BY_VALUE",
    label: str = "",
    document: bytes | None = None,
    document_name: str = "",
) -> LandedCost:
    from apps.core.files import clean_upload, store_file

    receipt = _draft_receipt(receipt_id)
    if amount is None or amount <= 0:
        raise BusinessRuleViolation("amount", "Le montant doit être positif.", field="amount")
    if kind not in LandedCost.Kind.values or allocation_method not in LandedCost.Method.values:
        raise BusinessRuleViolation("kind", "Type ou mode de répartition inconnu.", field="kind")
    stored = None
    if document:
        clean = clean_upload(document, allowed={"application/pdf", "image/jpeg", "image/png", "image/webp"})
        stored = store_file(
            clean,
            bucket="private",
            owner_module="procurement",
            original_name=document_name,
            prefix="landed-costs",
        )
    cost = LandedCost.objects.create(
        receipt=receipt,
        kind=kind,
        amount=amount,
        allocation_method=allocation_method,
        label=label.strip()[:120],
        supporting_file=stored,
    )
    ctx.audit(receipt, landed_cost=kind, amount=str(amount), method=allocation_method)
    return cost


@use_case(permission="procurement.manage_landed_costs", audit="procurement.landed_cost.remove")
def remove_landed_cost(ctx: UseCaseContext, *, receipt_id: UUID, cost_id: UUID) -> None:
    receipt = _draft_receipt(receipt_id)
    cost = receipt.landed_costs.get(pk=cost_id)
    ctx.audit(receipt, removed_landed_cost=cost.kind, amount=str(cost.amount))
    cost.delete()


def preview_costs(receipt: GoodsReceipt) -> dict[UUID, tuple[Decimal, Decimal]]:
    """(frais répartis, coût unitaire reçu) par ligne, tels qu'ils seront figés à la validation."""
    lines = list(receipt.lines.all())
    charges = [costing.Charge(c.amount, c.allocation_method) for c in receipt.landed_costs.all()]
    landed = costing.allocate(
        [costing.CostLine(line.pk, line.quantity, line.unit_price) for line in lines],
        charges,
        receipt.exchange_rate,
    )
    return {
        line.pk: (
            landed[line.pk],
            costing.unit_cost(line.unit_price, receipt.exchange_rate, landed[line.pk], line.quantity),
        )
        for line in lines
    }


def _tracking(product_ids) -> dict[UUID, str]:
    """Suivi de stock : celui de l'article s'il existe, sinon celui de la pièce, sinon sériel (véhicule)."""
    ids = list(product_ids)
    found = {a.product_id: a.tracking for a in inventory.availability_for(ids).values()}
    found.update(parts.tracking_of([i for i in ids if i not in found]))
    return {pid: found.get(pid, "SERIAL") for pid in ids}


def _post(
    ctx: UseCaseContext, receipt: GoodsReceipt, *, identity: dict, source: str, source_reference: str = ""
) -> GoodsReceipt:
    """Validation : coûts figés, entrées de stock, PMP recalculé, registre pour l'occasion (§7.10)."""
    lines = list(receipt.lines.select_related("purchase_order_line").all())
    if not lines:
        raise BusinessRuleViolation("receipt_empty", "Aucune ligne reçue.")
    if receipt.purchase_order_id:
        order = PurchaseOrder.objects.select_for_update().get(pk=receipt.purchase_order_id)
        received = received_quantities(order)
        for line in lines:
            pol = line.purchase_order_line
            if pol is not None and line.quantity > pol.quantity_ordered - received.get(pol.pk, 0):
                remaining = pol.quantity_ordered - received.get(pol.pk, 0)
                raise BusinessRuleViolation(
                    "over_receipt", f"Quantité reçue supérieure au reste à recevoir ({remaining})."
                )
    _check_currency(receipt.currency, receipt.exchange_rate)
    costs = preview_costs(receipt)
    tracking = _tracking([line.product_id for line in lines])
    now = time.now()
    year = time.business_year(now)
    receipt.number = f"REC-{year}-{next_number('goods_receipt', str(year)):05d}"
    receipt.posted_at = now
    receipt.save(update_fields=["number", "posted_at", "updated_at"])
    for line in lines:
        if tracking[line.product_id] == "SERIAL" and line.quantity != 1:
            raise BusinessRuleViolation(
                "serial_one",
                "Un article suivi à l'unité (véhicule, pièce d'occasion unique) se reçoit par 1.",
            )
        landed, unit_cost = costs[line.pk]
        movement = inventory.receive(
            ctx,
            product_id=line.product_id,
            tracking=tracking[line.product_id],
            quantity=line.quantity,
            unit_cost=unit_cost,
            reference=receipt.number,
            idempotency_key=f"receipt-line:{line.pk}",
        )
        entry_id = record_used_goods(
            ctx,
            product_id=line.product_id,
            identification=line.identification,
            seller_id=receipt.party_id,
            identity=identity,
            price=(line.unit_price * receipt.exchange_rate * line.quantity).quantize(Decimal("0.01")),
            landed=landed,
            payment_method=receipt.payment_method,
            source=source,
            source_reference=source_reference or receipt.number,
            acquired_at=receipt.received_at,
        )
        line.allocated_landed_cost = landed
        line.unit_cost = unit_cost
        line.stock_movement_id = movement.pk
        line.register_entry_id = entry_id
        line.save(
            update_fields=[
                "allocated_landed_cost",
                "unit_cost",
                "stock_movement",
                "register_entry_id",
                "updated_at",
            ]
        )
    receipt.transition_to(ReceiptStatus.POSTED, ctx=ctx)
    if receipt.purchase_order_id:
        _refresh_order_status(ctx, order)
    ctx.emit(
        ReceiptPosted(
            receipt_id=receipt.pk,
            number=receipt.number,
            purchase_order_id=receipt.purchase_order_id,
            lines=len(lines),
        )
    )
    return receipt


def supplier_identity(supplier: Supplier) -> dict:
    party = parties.get_party(supplier.party_id)
    return {
        "kind": "ORGANIZATION",
        "name": party.display_name,
        "address": supplier.address,
        "siret": party.siret,
    }


@use_case(permission="procurement.post_receipt", audit="procurement.receipt.post")
def post_receipt(ctx: UseCaseContext, *, receipt_id: UUID) -> GoodsReceipt:
    receipt = _draft_receipt(receipt_id)
    if receipt.supplier_id is None:
        raise BusinessRuleViolation("receipt_supplier", "Réception sans fournisseur.")
    _post(ctx, receipt, identity=supplier_identity(receipt.supplier), source="RECEIPT")
    ctx.audit(receipt, number=receipt.number, lines=receipt.lines.count())
    return receipt


# --- Achat direct (PRC-08) --------------------------------------------------------------------


@use_case(permission="procurement.record_direct_purchase", audit="procurement.direct_purchase")
def record_direct_purchase(
    ctx: UseCaseContext,
    *,
    kind: str,
    product_id: UUID,
    price: Decimal,
    payment_method: str,
    identification: str,
    seller: dict,
    purchased_at: date | None = None,
) -> DirectPurchase:
    """Tiers vendeur, réception validée, entrée de stock et inscription au registre en une transaction.

    `seller` : kind (PERSON | ORGANIZATION), first_name, last_name, company_name, siret, email, phone,
    address, birth_date, birth_place, document_type, document_number, document_issued_at, document_issued_by.
    Le produit est créé juste avant, dans la même transaction, par la couche de composition.
    """
    if kind not in DirectPurchase.Kind.values:
        raise BusinessRuleViolation("kind", "Type d'achat inconnu.", field="kind")
    if payment_method not in PAYMENT_METHODS:
        raise BusinessRuleViolation("payment_method", "Mode de règlement inconnu.", field="payment_method")
    if price is None or price < 0:
        raise BusinessRuleViolation("price", "Prix invalide.", field="price")
    seller_kind = seller.get("kind", "PERSON")
    if seller_kind == "ORGANIZATION":
        party, _ = parties.create_organization(
            company_name=seller.get("company_name", ""),
            siret=seller.get("siret", ""),
            email=seller.get("email", ""),
            phone=seller.get("phone", ""),
        )
        name = party.display_name
    else:
        if not (seller.get("last_name", "").strip() and seller.get("first_name", "").strip()):
            raise BusinessRuleViolation(
                "seller_name", "Nom et prénom du vendeur obligatoires.", field="last_name"
            )
        try:
            party, _ = parties.match_or_create_party(
                first_name=seller["first_name"],
                last_name=seller["last_name"],
                email=seller.get("email", ""),
                phone=seller.get("phone", ""),
            )
        except ValueError as exc:
            raise BusinessRuleViolation("phone", "Téléphone invalide.", field="phone") from exc
        name = f"{seller['first_name'].strip()} {seller['last_name'].strip()}"
    identity = {
        "kind": seller_kind,
        "name": name,
        "address": seller.get("address", "").strip(),
        "birth_date": str(seller.get("birth_date") or ""),
        "birth_place": seller.get("birth_place", "").strip(),
        "document_type": seller.get("document_type", ""),
        "document_number": seller.get("document_number", "").strip(),
        "document_issued_at": str(seller.get("document_issued_at") or ""),
        "document_issued_by": seller.get("document_issued_by", "").strip(),
        "siret": seller.get("siret", "").strip(),
    }
    day = purchased_at or time.business_date()
    receipt = GoodsReceipt.objects.create(
        party_id=party.id,
        received_at=day,
        currency="EUR",
        exchange_rate=Decimal("1"),
        payment_method=payment_method,
        received_by=ctx.actor,
    )
    GoodsReceiptLine.objects.create(
        receipt=receipt,
        product_id=product_id,
        quantity=1,
        unit_price=price,
        identification=identification.strip()[:60],
    )
    _post(ctx, receipt, identity=identity, source="DIRECT_PURCHASE")
    line = receipt.lines.get()
    purchase = DirectPurchase.objects.create(
        seller_id=party.id,
        kind=kind,
        purchased_at=day,
        product_id=product_id,
        price=price,
        payment_method=payment_method,
        receipt=receipt,
        register_entry_id=line.register_entry_id,
        recorded_by=ctx.actor,
    )
    ctx.audit(
        purchase, receipt=receipt.number, price=str(price), kind=kind, registered=bool(line.register_entry_id)
    )
    return purchase


# --- Retour fournisseur (PRC-09) --------------------------------------------------------------


def returned_quantities(receipt: GoodsReceipt) -> dict[UUID, int]:
    rows = (
        SupplierReturnLine.objects.filter(receipt_line__receipt=receipt)
        .values("receipt_line_id")
        .annotate(q=Sum("quantity"))
    )
    return {r["receipt_line_id"]: r["q"] for r in rows}


@use_case(permission="procurement.manage_returns", audit="procurement.supplier_return")
def return_to_supplier(
    ctx: UseCaseContext, *, receipt_id: UUID, quantities: dict[UUID, int], reason: str
) -> SupplierReturn:
    """Sortie de stock liée à la réception d'origine, au coût de cette réception."""
    receipt = GoodsReceipt.objects.select_for_update().get(pk=receipt_id)
    if receipt.status != ReceiptStatus.POSTED:
        raise BusinessRuleViolation(
            "receipt_not_posted", "Seule une réception validée peut faire l'objet d'un retour."
        )
    if not reason.strip():
        raise BusinessRuleViolation("reason", "Indiquez le motif du retour.", field="reason")
    wanted = {k: v for k, v in quantities.items() if v}
    if not wanted:
        raise BusinessRuleViolation("quantity", "Indiquez au moins une quantité à retourner.")
    returned = returned_quantities(receipt)
    lines = {line.pk: line for line in receipt.lines.all()}
    now = time.now()
    year = time.business_year(now)
    ret = SupplierReturn.objects.create(
        number=f"RFO-{year}-{next_number('supplier_return', str(year)):05d}",
        supplier=receipt.supplier,
        receipt=receipt,
        reason=reason.strip()[:300],
        returned_at=time.business_date(now),
        recorded_by=ctx.actor,
    )
    for line_id, quantity in wanted.items():
        line = lines.get(line_id)
        if line is None:
            raise BusinessRuleViolation("line", "Ligne inconnue.")
        left = line.quantity - returned.get(line_id, 0)
        if quantity < 0 or quantity > left:
            raise BusinessRuleViolation("quantity", f"Quantité à retourner invalide (au plus {left}).")
        movement = inventory.issue(
            ctx,
            product_id=line.product_id,
            quantity=quantity,
            reference=f"{ret.number} ({receipt.number})",
            idempotency_key=f"supplier-return:{ret.pk}:{line_id}",
            unit_cost=line.unit_cost,
        )
        SupplierReturnLine.objects.create(
            supplier_return=ret,
            receipt_line=line,
            product_id=line.product_id,
            quantity=quantity,
            unit_cost=line.unit_cost,
            stock_movement_id=movement.pk,
        )
    ctx.audit(ret, receipt=receipt.number, lines=len(wanted), reason=reason.strip())
    return ret
