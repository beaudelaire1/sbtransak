"""Devis et commandes (SPEC §5.11, §7.3, §7.4, §8.1, §8.4)."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from uuid import UUID

from django.core.exceptions import PermissionDenied

from apps.catalog import api as catalog
from apps.core import api as core
from apps.core import time
from apps.core.errors import BusinessRuleViolation
from apps.core.sequences import next_number
from apps.core.usecase import UseCaseContext, use_case
from apps.inventory import api as inventory
from apps.parties import api as parties
from apps.sales.domain.states import OrderStatus, QuoteStatus
from apps.sales.events import OrderClosed, OrderConfirmed, QuoteAccepted, QuoteSent
from apps.sales.models import Order, OrderLine, Quote, QuoteLine, QuoteVersion
from apps.sales.services import hooks
from apps.sales.services.pricing import document_totals, priced_line

HOLDER = "sales.order_line:{}"


def _number(prefix: str, key: str) -> str:
    year = time.business_year()
    return f"{prefix}-{year}-{next_number(key, str(year)):05d}"


def _active_customer(customer_id: UUID) -> None:
    c = parties.customer(customer_id)
    if c.archived:
        raise BusinessRuleViolation(
            "customer_archived", "Ce client est archivé (fusionné).", field="customer_id"
        )


# --- Devis ------------------------------------------------------------------------------------


def _draft_version(quote_id: UUID) -> tuple[Quote, QuoteVersion]:
    quote = Quote.objects.select_for_update().get(pk=quote_id)
    version = QuoteVersion.objects.select_for_update().get(pk=quote.current_version_id)
    if quote.status != QuoteStatus.DRAFT or version.status != QuoteVersion.Status.DRAFT:
        raise BusinessRuleViolation(
            "quote_frozen", "Ce devis est envoyé : créez une nouvelle version pour le modifier (SAL-03)."
        )
    return quote, version


def _refresh_quote_totals(version: QuoteVersion) -> None:
    for k, v in document_totals(version.lines.all()).items():
        setattr(version, k, v)
    version.save(update_fields=["subtotal", "discount_total", "tax_total", "total", "updated_at"])


@use_case(permission="sales.manage_quotes", audit="sales.quote.create")
def create_quote(
    ctx: UseCaseContext,
    *,
    customer_id: UUID,
    lead_id: UUID | None = None,
    valid_until: date | None = None,
    terms: str = "",
) -> Quote:
    _active_customer(customer_id)
    days = core.sales_settings().quote_validity_days
    quote = Quote.objects.create(
        number=_number("DEV", "quote"), customer_id=customer_id, lead_id=lead_id, created_by=ctx.actor
    )
    version = QuoteVersion.objects.create(
        quote=quote,
        version_no=1,
        valid_until=valid_until or time.business_date() + timedelta(days=days),
        terms=terms.strip(),
    )
    quote.current_version = version
    quote.save(update_fields=["current_version", "updated_at"])
    return quote


@use_case(permission="sales.manage_quotes", audit="sales.quote.update")
def update_quote(ctx: UseCaseContext, *, quote_id: UUID, valid_until: date, terms: str = "") -> Quote:
    quote, version = _draft_version(quote_id)
    if valid_until < time.business_date():
        raise BusinessRuleViolation("valid_until", "La date de validité est passée.", field="valid_until")
    version.valid_until, version.terms = valid_until, terms.strip()
    version.save(update_fields=["valid_until", "terms", "updated_at"])
    return quote


@use_case(permission="sales.manage_quotes", audit="sales.quote.line")
def set_quote_line(
    ctx: UseCaseContext,
    *,
    quote_id: UUID,
    product_id: UUID,
    quantity: int,
    unit_price: Decimal | None = None,
    discount_kind: str = "",
    discount_value: Decimal = Decimal("0"),
) -> QuoteLine:
    """Ajoute la ligne, ou remplace celle du même produit."""
    quote, version = _draft_version(quote_id)
    values = priced_line(
        ctx,
        product_id=product_id,
        quantity=quantity,
        unit_price=unit_price,
        discount_kind=discount_kind,
        discount_value=discount_value,
    )
    line = version.lines.filter(product_id=product_id).first()
    if line is None:
        line = QuoteLine(version=version, position=version.lines.count())
    for k, v in values.items():
        setattr(line, k, v)
    line.save()
    _refresh_quote_totals(version)
    ctx.audit(quote, sku=values["sku_snapshot"], quantity=quantity, net=str(values["line_net"]))
    return line


@use_case(permission="sales.manage_quotes", audit="sales.quote.line_remove")
def remove_quote_line(ctx: UseCaseContext, *, quote_id: UUID, line_id: UUID) -> None:
    quote, version = _draft_version(quote_id)
    version.lines.filter(pk=line_id).delete()
    _refresh_quote_totals(version)
    ctx.audit(quote, removed_line=str(line_id))


@use_case(permission="sales.send_quote", audit="sales.quote.send")
def send_quote(ctx: UseCaseContext, *, quote_id: UUID) -> Quote:
    """§7.3 DRAFT → SENT : version figée, PDF scellé, e-mail au client (événement)."""
    from apps.core.files import CleanFile, store_file
    from apps.core.pdf import render_pdf

    quote, version = _draft_version(quote_id)
    lines = list(version.lines.all())
    if not lines:
        raise BusinessRuleViolation("quote_empty", "Ajoutez au moins une ligne avant l'envoi.")
    if version.valid_until < time.business_date():
        raise BusinessRuleViolation("valid_until", "La date de validité est passée.", field="valid_until")
    version.issued_at = time.now()
    pdf = render_pdf(
        "sales/pdf/quote.html",
        {
            "quote": quote,
            "version": version,
            "lines": lines,
            "customer": parties.snapshot(quote.customer_id),
            "seller": core.seller_identity(),
            "business": core.business_info(),
            "settings": core.sales_settings(),
        },
    )
    stored = store_file(
        CleanFile(content=pdf.content, mime_type="application/pdf", sha256=pdf.sha256),
        bucket="private",
        owner_module="sales",
        original_name=f"{quote.number}-v{version.version_no}.pdf",
        prefix="quotes",
    )
    # Gel en une seule écriture : le déclencheur interdit ensuite toute modification (SAL-03).
    QuoteVersion.objects.filter(pk=version.pk).update(
        status=QuoteVersion.Status.FROZEN, issued_at=version.issued_at, pdf=stored, updated_at=time.now()
    )
    quote.transition_to(QuoteStatus.SENT, ctx=ctx)
    ctx.emit(QuoteSent(quote_id=quote.pk, number=quote.number, version_no=version.version_no))
    return quote


@use_case(permission="sales.send_quote", audit="sales.quote.revise")
def revise_quote(ctx: UseCaseContext, *, quote_id: UUID) -> Quote:
    """SAL-03 : nouvelle version n+1 reprise de la précédente ; les versions envoyées restent consultables."""
    quote = Quote.objects.select_for_update().get(pk=quote_id)
    previous = quote.current_version
    days = core.sales_settings().quote_validity_days
    version = QuoteVersion.objects.create(
        quote=quote,
        version_no=previous.version_no + 1,
        valid_until=max(previous.valid_until, time.business_date() + timedelta(days=days)),
        terms=previous.terms,
        subtotal=previous.subtotal,
        discount_total=previous.discount_total,
        tax_total=previous.tax_total,
        total=previous.total,
    )
    QuoteLine.objects.bulk_create(
        QuoteLine(
            version=version,
            **{
                f.name: getattr(line, f.name)
                for f in QuoteLine._meta.concrete_fields
                if f.name not in ("id", "version", "created_at", "updated_at")
            },
        )
        for line in previous.lines.all()
    )
    quote.transition_to(QuoteStatus.DRAFT, ctx=ctx, reason=f"Version {version.version_no}")
    quote.current_version = version
    quote.save(update_fields=["current_version", "updated_at"])
    return quote


def _accept(ctx: UseCaseContext, quote: Quote, *, by_customer: bool, note: str = "", proof=None) -> Quote:
    if quote.status != QuoteStatus.SENT:
        raise BusinessRuleViolation("quote_not_sent", "Seul un devis envoyé peut être accepté.")
    if time.business_date() > quote.current_version.valid_until:
        raise BusinessRuleViolation("quote_expired", "Ce devis a dépassé sa date de validité.")
    quote.accepted_at = time.now()
    quote.acceptance_note = note.strip()[:300]
    quote.acceptance_proof = proof
    quote.save(update_fields=["accepted_at", "acceptance_note", "acceptance_proof", "updated_at"])
    quote.transition_to(QuoteStatus.ACCEPTED, ctx=ctx, reason=note.strip()[:300])
    ctx.emit(QuoteAccepted(quote_id=quote.pk, number=quote.number, by_customer=by_customer))
    return quote


@use_case(permission="sales.record_acceptance", audit="sales.quote.accept")
def record_acceptance(
    ctx: UseCaseContext, *, quote_id: UUID, note: str, proof: bytes | None = None, proof_name: str = ""
) -> Quote:
    """SAL-05 : acceptation reçue par un autre canal, avec sa preuve (document joint ou description)."""
    from apps.core.files import clean_upload, store_file

    if not note.strip() and not proof:
        raise BusinessRuleViolation(
            "proof", "Joignez la preuve de l'acceptation ou décrivez-la.", field="note"
        )
    stored = None
    if proof:
        clean = clean_upload(proof, allowed={"application/pdf", "image/jpeg", "image/png", "image/webp"})
        stored = store_file(
            clean, bucket="private", owner_module="sales", original_name=proof_name, prefix="quotes"
        )
    quote = Quote.objects.select_for_update().get(pk=quote_id)
    return _accept(ctx, quote, by_customer=False, note=note, proof=stored)


@use_case(permission="sales.send_quote", audit="sales.quote.decline")
def decline_quote(ctx: UseCaseContext, *, quote_id: UUID, reason: str = "") -> Quote:
    quote = Quote.objects.select_for_update().get(pk=quote_id)
    quote.decline_reason = reason.strip()[:300]
    quote.save(update_fields=["decline_reason", "updated_at"])
    quote.transition_to(QuoteStatus.DECLINED, ctx=ctx, reason=reason.strip()[:300])
    return quote


def expire_quotes() -> int:
    """§7.3 : à la fin du jour de validité (heure de Cayenne), le devis envoyé expire."""
    ctx = UseCaseContext.system()
    count = 0
    today = time.business_date()
    for quote in Quote.objects.filter(status=QuoteStatus.SENT, current_version__valid_until__lt=today):
        _expire(ctx, quote_id=quote.pk)
        count += 1
    return count


@use_case(permission=None, public=True, audit="sales.quote.expire")
def _expire(ctx: UseCaseContext, *, quote_id: UUID) -> None:
    quote = Quote.objects.select_for_update().get(pk=quote_id)
    if quote.status == QuoteStatus.SENT:
        quote.transition_to(QuoteStatus.EXPIRED, ctx=ctx, reason="Date de validité dépassée")


@use_case(permission="sales.create_order", audit="sales.quote.convert")
def convert_quote(ctx: UseCaseContext, *, quote_id: UUID) -> Order:
    """SAL-06 : la commande reprend la version acceptée et réserve le stock, ou échoue explicitement."""
    if not ctx.has_perm("sales.confirm_order"):
        raise PermissionDenied("sales.confirm_order")
    quote = Quote.objects.select_for_update().get(pk=quote_id)
    if quote.status != QuoteStatus.ACCEPTED:
        raise BusinessRuleViolation("quote_not_accepted", "Seul un devis accepté se convertit en commande.")
    version = quote.current_version
    order = _new_order(ctx, customer_id=quote.customer_id, source=Order.Source.QUOTE, quote_version=version)
    OrderLine.objects.bulk_create(
        OrderLine(
            order=order,
            **{
                f.name: getattr(line, f.name)
                for f in QuoteLine._meta.concrete_fields
                if f.name not in ("id", "version", "created_at", "updated_at")
            },
        )
        for line in version.lines.all()
    )
    _refresh_order_totals(order)
    _confirm(ctx, order)
    quote.transition_to(QuoteStatus.CONVERTED, ctx=ctx, reason=order.number)
    return order


# --- Commandes --------------------------------------------------------------------------------


def _new_order(
    ctx: UseCaseContext,
    *,
    customer_id: UUID,
    source: str,
    quote_version: QuoteVersion | None = None,
    notes: str = "",
) -> Order:
    _active_customer(customer_id)
    return Order.objects.create(
        number=_number("CMD", "order"),
        customer_id=customer_id,
        source=source,
        source_quote_version=quote_version,
        billing_address_snapshot=parties.snapshot(customer_id, purpose="billing"),
        delivery_address_snapshot=parties.snapshot(customer_id, purpose="delivery"),
        notes=notes.strip(),
        created_by=ctx.actor,
    )


def _draft_order(order_id: UUID) -> Order:
    order = Order.objects.select_for_update().get(pk=order_id)
    if order.status != OrderStatus.DRAFT:
        raise BusinessRuleViolation("order_locked", "Commande confirmée : ses lignes ne se modifient plus.")
    return order


def _refresh_order_totals(order: Order) -> None:
    for k, v in document_totals(order.lines.all()).items():
        setattr(order, k, v)
    order.save(update_fields=["subtotal", "discount_total", "tax_total", "total", "updated_at"])


@use_case(permission="sales.create_order", audit="sales.order.create")
def create_order(
    ctx: UseCaseContext, *, customer_id: UUID, source: str = "COUNTER", notes: str = ""
) -> Order:
    if source not in (Order.Source.COUNTER, Order.Source.PHONE):
        raise BusinessRuleViolation("source", "Origine de commande inconnue.", field="source")
    return _new_order(ctx, customer_id=customer_id, source=source, notes=notes)


@use_case(permission="sales.create_order", audit="sales.order.update")
def update_order(ctx: UseCaseContext, *, order_id: UUID, notes: str = "") -> Order:
    order = Order.objects.select_for_update().get(pk=order_id)
    if order.status in (OrderStatus.CANCELLED, OrderStatus.REJECTED, OrderStatus.COMPLETED):
        raise BusinessRuleViolation("order_closed", "Commande close.")
    order.notes = notes.strip()
    order.save(update_fields=["notes", "updated_at"])
    return order


@use_case(permission="sales.create_order", audit="sales.order.line")
def set_order_line(
    ctx: UseCaseContext,
    *,
    order_id: UUID,
    product_id: UUID,
    quantity: int,
    unit_price: Decimal | None = None,
    discount_kind: str = "",
    discount_value: Decimal = Decimal("0"),
) -> OrderLine:
    order = _draft_order(order_id)
    values = priced_line(
        ctx,
        product_id=product_id,
        quantity=quantity,
        unit_price=unit_price,
        discount_kind=discount_kind,
        discount_value=discount_value,
    )
    available = inventory.availability_for([product_id]).get(product_id)
    if available is None or available.available < quantity:  # D-03 : pas de vente sur commande
        raise BusinessRuleViolation(
            "unavailable",
            f"« {values['description_snapshot']} » : {available.available if available else 0} "
            "disponible(s) (BR-21).",
            field="quantity",
        )
    line = order.lines.filter(product_id=product_id).first()
    if line is None:
        line = OrderLine(order=order, position=order.lines.count())
    for k, v in values.items():
        setattr(line, k, v)
    line.save()
    _refresh_order_totals(order)
    ctx.audit(order, sku=values["sku_snapshot"], quantity=quantity, net=str(values["line_net"]))
    return line


@use_case(permission="sales.create_order", audit="sales.order.line_remove")
def remove_order_line(ctx: UseCaseContext, *, order_id: UUID, line_id: UUID) -> None:
    order = _draft_order(order_id)
    order.lines.filter(pk=line_id).delete()
    _refresh_order_totals(order)
    ctx.audit(order, removed_line=str(line_id))


def _confirm(ctx: UseCaseContext, order: Order) -> None:
    """Réserve chaque ligne (§7.6). Disponibilité insuffisante : refus explicite, rien n'est réservé."""
    lines = list(order.lines.all())
    if not lines:
        raise BusinessRuleViolation("order_empty", "Ajoutez au moins une ligne (BR-30).")
    names = catalog.products_by_ids([line.product_id for line in lines], with_images=False)
    states = inventory.allocation_states([line.allocation_id for line in lines])
    for line in lines:
        if line.allocation_id:
            state = states.get(line.allocation_id)
            if state and state[0] == "ACTIVE" and state[2] is None:
                continue
            if state and state[0] == "ACTIVE":
                # Commande en ligne confirmée (§7.4) : l'allocation à échéance devient ferme.
                inventory.release(
                    ctx, allocation_id=line.allocation_id, reason=f"Confirmation {order.number}"
                )
        try:
            ref = inventory.allocate(
                ctx,
                product_id=line.product_id,
                quantity=line.quantity,
                holder=HOLDER.format(line.pk),
                expires_at=None,
            )
        except inventory.StockUnavailable as exc:
            title = names[line.product_id].title if line.product_id in names else line.description_snapshot
            raise BusinessRuleViolation(
                "unavailable",
                f"« {title} » n'est plus disponible en quantité suffisante ({exc.available} disponible(s)).",
            ) from exc
        line.allocation_id = ref.id
        line.save(update_fields=["allocation_id", "updated_at"])
    order.confirmed_at = time.now()
    order.save(update_fields=["confirmed_at", "updated_at"])
    order.transition_to(OrderStatus.CONFIRMED, ctx=ctx)
    ctx.emit(OrderConfirmed(order_id=order.pk, number=order.number))


@use_case(permission="sales.confirm_order", audit="sales.order.confirm")
def confirm_order(ctx: UseCaseContext, *, order_id: UUID) -> Order:
    order = Order.objects.select_for_update().get(pk=order_id)
    _confirm(ctx, order)
    return order


def _release_all(ctx: UseCaseContext, order: Order, reason: str) -> None:
    for line in order.lines.exclude(allocation_id=None):
        inventory.release(ctx, allocation_id=line.allocation_id, reason=reason)


@use_case(permission="sales.cancel_order", audit="sales.order.cancel")
def cancel_order(ctx: UseCaseContext, *, order_id: UUID, reason: str) -> Order:
    """§7.4 et SAL-12 : allocations libérées.

    Une commande réglée ou facturée exige au préalable remboursement et avoirs.
    """
    order = Order.objects.select_for_update().get(pk=order_id)
    if not reason.strip():
        raise BusinessRuleViolation("reason", "Indiquez le motif de l'annulation.", field="reason")
    if order.status == OrderStatus.CONFIRMED:
        if any(delivered_quantities(order.pk).values()):
            raise BusinessRuleViolation(
                "order_delivered", "Une ligne a été remise : enregistrez un retour client."
            )
        problems = hooks.billing().cancellation_problems(order.pk)
        if problems:
            raise BusinessRuleViolation("order_has_money", " ".join(problems))
        for f in order.fulfillments.filter(status__in=["PLANNED", "READY"]):
            f.transition_to("CANCELLED", ctx=ctx, reason="Commande annulée")
    order.cancel_reason = reason.strip()[:300]
    order.save(update_fields=["cancel_reason", "updated_at"])
    _release_all(ctx, order, f"Commande {order.number} annulée")
    order.transition_to(OrderStatus.CANCELLED, ctx=ctx, reason=reason.strip()[:300])
    ctx.emit(
        OrderClosed(order_id=order.pk, number=order.number, status=order.status, reason=order.cancel_reason)
    )
    return order


def delivered_quantities(order_id: UUID) -> dict[UUID, int]:
    from django.db.models import Q, Sum

    rows = (
        OrderLine.objects.filter(order_id=order_id)
        .annotate(
            delivered=Sum(
                "fulfillment_lines__quantity", filter=Q(fulfillment_lines__fulfillment__status="HANDED_OVER")
            )
        )
        .values_list("pk", "delivered")
    )
    return {pk: d or 0 for pk, d in rows}


def refresh_completion(ctx: UseCaseContext, order_id: UUID) -> None:
    """§7.4 CONFIRMED → COMPLETED quand toutes les lignes sont remises et facturées."""
    order = Order.objects.select_for_update().get(pk=order_id)
    if order.status != OrderStatus.CONFIRMED:
        return
    delivered = delivered_quantities(order_id)
    invoiced = hooks.billing().invoiced_quantities(order_id)
    if all(
        delivered.get(line.pk, 0) >= line.quantity and invoiced.get(line.pk, 0) >= line.quantity
        for line in order.lines.all()
    ):
        order.transition_to(OrderStatus.COMPLETED, ctx=ctx, reason="Remise et facturation complètes")
