"""Vente en ligne (SPEC §5.11, §7.4, lot 4) : panier, commande soumise, rétractation.

D-01 non tranchée : une commande en ligne de pièces est « soumise », à confirmer par un commercial ;
un véhicule ne se commande pas en ligne, il fait l'objet d'une demande de réservation (SAL-11).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal
from uuid import UUID

from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction

from apps.catalog import api as catalog
from apps.content import api as content
from apps.core import api as core
from apps.core import time
from apps.core.errors import BusinessRuleViolation
from apps.core.usecase import UseCaseContext, use_case
from apps.inventory import api as inventory
from apps.parties import api as parties
from apps.sales.domain.states import OrderStatus
from apps.sales.events import OrderClosed, OrderSubmitted, WithdrawalRequested
from apps.sales.models import Cart, CartLine, CustomerReturn, Order, OrderLine, Quote
from apps.sales.services.execution import create_return, withdrawal_deadline
from apps.sales.services.pricing import document_totals, priced_line
from apps.sales.services.selling import HOLDER, _active_customer, _number, _release_all

CART_DAYS = 30
MAX_LINE_QUANTITY = 99
MAX_CART_LINES = 50
ZERO = Decimal("0.00")


# --- Panier (SAL-01) --------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class CartLineView:
    product_id: UUID
    sku: str
    title: str
    slug: str
    image_url: str
    quantity: int
    available: int
    unit_price: Decimal
    list_price: Decimal
    line_total: Decimal
    problem: str  # vide si la ligne peut être commandée

    @property
    def orderable(self) -> bool:
        return not self.problem


@dataclass(frozen=True, slots=True)
class CartView:
    lines: tuple[CartLineView, ...]
    total: Decimal

    @property
    def count(self) -> int:
        return sum(x.quantity for x in self.lines)

    @property
    def orderable(self) -> bool:
        return bool(self.lines) and all(x.orderable for x in self.lines)


def _owner(session_key: str | None, customer_id: UUID | None) -> dict:
    if customer_id:
        return {"customer_id": customer_id}
    if session_key:
        return {"session_key": session_key}
    raise BusinessRuleViolation("cart_owner", "Panier indisponible : activez les cookies.")


def _cart(session_key: str | None, customer_id: UUID | None, *, create: bool) -> Cart | None:
    owner = _owner(session_key, customer_id)
    cart = Cart.objects.select_for_update().filter(**owner).first()
    expires = time.now() + timedelta(days=CART_DAYS)
    if cart is None and create:
        try:
            with transaction.atomic():
                cart = Cart.objects.create(**owner, expires_at=expires)
        except IntegrityError:  # double clic : l'autre requête l'a créé
            cart = Cart.objects.select_for_update().get(**owner)
    elif cart is not None:
        Cart.objects.filter(pk=cart.pk).update(expires_at=expires)
    return cart


def _check_orderable(product_id: UUID, quantity: int) -> catalog.ProductView:
    product = catalog.get_product(product_id)
    if not product.is_public:
        raise BusinessRuleViolation("not_public", "Ce produit n'est plus en ligne.")
    if product.kind != "PART":
        raise BusinessRuleViolation(
            "vehicle_online",
            "Un véhicule ne se commande pas en ligne : faites une demande de réservation (SAL-11).",
        )
    if not 1 <= quantity <= MAX_LINE_QUANTITY:
        raise BusinessRuleViolation("quantity", f"Quantité entre 1 et {MAX_LINE_QUANTITY}.", field="quantity")
    a = inventory.availability_for([product_id]).get(product_id)
    available = a.available if a else 0
    if quantity > available:  # D-03 : pas de vente sur commande
        raise BusinessRuleViolation(
            "unavailable",
            f"« {product.title} » : {max(available, 0)} disponible(s).",
            field="quantity",
        )
    return product


@transaction.atomic
def add_to_cart(
    *, session_key: str | None, customer_id: UUID | None, product_id: UUID, quantity: int = 1
) -> int:
    """Ajoute au panier (la quantité s'additionne). Renvoie la quantité de la ligne."""
    cart = _cart(session_key, customer_id, create=True)
    line = CartLine.objects.filter(cart=cart, product_id=product_id).first()
    wanted = (line.quantity if line else 0) + quantity
    _check_orderable(product_id, wanted)
    if line is None:
        if cart.lines.count() >= MAX_CART_LINES:
            raise BusinessRuleViolation("cart_full", f"{MAX_CART_LINES} articles différents au plus.")
        CartLine.objects.create(cart=cart, product_id=product_id, quantity=wanted)
    else:
        CartLine.objects.filter(pk=line.pk).update(quantity=wanted, updated_at=time.now())
    return wanted


@transaction.atomic
def set_cart_quantity(
    *, session_key: str | None, customer_id: UUID | None, product_id: UUID, quantity: int
) -> None:
    cart = _cart(session_key, customer_id, create=False)
    if cart is None:
        return
    if quantity <= 0:
        CartLine.objects.filter(cart=cart, product_id=product_id).delete()
        return
    _check_orderable(product_id, quantity)
    CartLine.objects.filter(cart=cart, product_id=product_id).update(quantity=quantity, updated_at=time.now())


@transaction.atomic
def merge_session_cart(*, session_key: str, customer_id: UUID) -> None:
    """À la connexion : le panier du visiteur rejoint celui du client (quantités plafonnées au stock)."""
    guest = Cart.objects.select_for_update().filter(session_key=session_key).first()
    if guest is None:
        return
    cart = _cart(None, customer_id, create=True)
    for line in guest.lines.all():
        existing = CartLine.objects.filter(cart=cart, product_id=line.product_id).first()
        quantity = min(MAX_LINE_QUANTITY, line.quantity + (existing.quantity if existing else 0))
        if existing:
            CartLine.objects.filter(pk=existing.pk).update(quantity=quantity)
        else:
            CartLine.objects.create(cart=cart, product_id=line.product_id, quantity=quantity)
    guest.delete()


def cart_view(*, session_key: str | None, customer_id: UUID | None) -> CartView:
    """Prix et disponibilité recalculés à chaque affichage (SAL-01)."""
    try:
        owner = _owner(session_key, customer_id)
    except BusinessRuleViolation:
        return CartView(lines=(), total=ZERO)
    lines = list(CartLine.objects.filter(**{f"cart__{k}": v for k, v in owner.items()}))
    ids = [x.product_id for x in lines]
    products = catalog.products_by_ids(ids)
    stock = inventory.availability_for(ids)
    out = []
    for line in lines:
        p = products.get(line.product_id)
        if p is None:
            continue
        a = stock.get(line.product_id)
        available = max(a.available, 0) if a else 0
        problem = ""
        if not p.is_public or p.kind != "PART":
            problem = "Ce produit n'est plus en vente en ligne."
        elif available <= 0:
            problem = "Ce produit n'est plus disponible."
        elif line.quantity > available:
            problem = f"Plus que {available} disponible(s) : ajustez la quantité."
        price = p.price.effective_price
        out.append(
            CartLineView(
                product_id=p.id,
                sku=p.sku,
                title=p.title,
                slug=p.slug,
                image_url=p.main_image.url if p.main_image else "",
                quantity=line.quantity,
                available=available,
                unit_price=price,
                list_price=p.list_price,
                line_total=(price * line.quantity).quantize(Decimal("0.01")),
                problem=problem,
            )
        )
    return CartView(lines=tuple(out), total=sum((x.line_total for x in out), ZERO))


def cart_count(*, session_key: str | None, customer_id: UUID | None) -> int:
    from django.db.models import Sum

    try:
        owner = _owner(session_key, customer_id)
    except BusinessRuleViolation:
        return 0
    return (
        CartLine.objects.filter(**{f"cart__{k}": v for k, v in owner.items()}).aggregate(n=Sum("quantity"))[
            "n"
        ]
        or 0
    )


def purge_expired_carts() -> int:
    return Cart.objects.filter(expires_at__lt=time.now()).delete()[0]


# --- Commande en ligne (§7.4 : — → SUBMITTED) -------------------------------------------------


def _own_customer(ctx: UseCaseContext) -> UUID:
    if ctx.actor is None or not ctx.actor.is_authenticated:
        raise PermissionDenied("account")
    party_id = parties.party_id_for_user(ctx.actor.pk)
    if party_id is None:
        raise PermissionDenied("account")
    return party_id


@use_case(public=True, audit="sales.order.submit")
def submit_online_order(
    ctx: UseCaseContext,
    *,
    cgv_version_id: UUID,
    idempotency_key: str,
    expected_total: Decimal,
    notes: str = "",
) -> Order:
    """SAL-08, SAL-10, BR-33 : commande soumise, CGV acceptées tracées, stock alloué pour la durée D-02.

    Idempotente : la même clé renvoie la même commande (double clic, rechargement).
    """
    customer_id = _own_customer(ctx)
    key = (idempotency_key or "").strip()[:64]
    if not key:
        raise BusinessRuleViolation("idempotency", "Requête invalide : rechargez la page.")
    existing = Order.objects.filter(idempotency_key=f"web:{key}").first()
    if existing is not None:
        if existing.customer_id != customer_id:
            raise PermissionDenied("order")
        return existing
    current_cgv = content.current_legal_version_id("CGV")
    if current_cgv is None:
        raise BusinessRuleViolation("cgv_missing", "Les conditions générales de vente ne sont pas publiées.")
    if cgv_version_id != current_cgv:
        raise BusinessRuleViolation(
            "cgv_changed", "Les conditions générales ont changé : relisez-les avant de valider.", field="cgv"
        )
    _active_customer(customer_id)
    cart = Cart.objects.select_for_update().filter(customer_id=customer_id).first()
    lines = list(cart.lines.order_by("created_at")) if cart else []
    if not lines:
        raise BusinessRuleViolation("cart_empty", "Votre panier est vide.")
    order = Order.objects.create(
        number=_number("CMD", "order"),
        customer_id=customer_id,
        source=Order.Source.WEB,
        billing_address_snapshot=parties.snapshot(customer_id, purpose="billing"),
        delivery_address_snapshot=parties.snapshot(customer_id, purpose="delivery"),
        notes=notes.strip()[:2000],
        cgv_version_id=cgv_version_id,
        accepted_ip=ctx.ip,
        idempotency_key=f"web:{key}",
        submitted_at=time.now(),
        created_by=ctx.actor,
    )
    expires = time.now() + timedelta(hours=core.sales_settings().online_allocation_hours)
    for position, cl in enumerate(lines):
        product = _check_orderable(cl.product_id, cl.quantity)
        values = priced_line(ctx, product_id=cl.product_id, quantity=cl.quantity, catalog_price=True)
        line = OrderLine.objects.create(order=order, position=position, **values)
        try:
            ref = inventory.allocate(
                ctx,
                product_id=cl.product_id,
                quantity=cl.quantity,
                holder=HOLDER.format(line.pk),
                expires_at=expires,
            )
        except inventory.StockUnavailable as exc:
            raise BusinessRuleViolation(
                "unavailable", f"« {product.title} » vient d'être vendu : {exc.available} disponible(s)."
            ) from exc
        OrderLine.objects.filter(pk=line.pk).update(allocation_id=ref.id)
    for k, v in document_totals(order.lines.all()).items():
        setattr(order, k, v)
    if order.total != expected_total:
        raise BusinessRuleViolation(
            "price_changed", "Un prix a changé depuis l'affichage du panier : vérifiez le nouveau total."
        )
    order.save(update_fields=["subtotal", "discount_total", "tax_total", "total", "updated_at"])
    # §7.4 « — → SUBMITTED » : lignes saisies dans la même transaction, puis soumission.
    order.transition_to(OrderStatus.SUBMITTED, ctx=ctx, reason="Commande en ligne")
    cart.lines.all().delete()
    ctx.emit(OrderSubmitted(order_id=order.pk, number=order.number))
    ctx.audit(order, total=str(order.total), cgv=str(cgv_version_id), ip=ctx.ip or "")
    return order


@use_case(permission="sales.confirm_order", audit="sales.order.reject")
def reject_order(ctx: UseCaseContext, *, order_id: UUID, reason: str) -> Order:
    """§7.4 SUBMITTED → REJECTED : motif obligatoire, allocations libérées, e-mail au client."""
    if not reason.strip():
        raise BusinessRuleViolation("reason", "Indiquez le motif du rejet.", field="reason")
    order = Order.objects.select_for_update().get(pk=order_id)
    order.cancel_reason = reason.strip()[:300]
    order.save(update_fields=["cancel_reason", "updated_at"])
    _release_all(ctx, order, f"Commande {order.number} rejetée")
    order.transition_to(OrderStatus.REJECTED, ctx=ctx, reason=order.cancel_reason)
    ctx.emit(
        OrderClosed(order_id=order.pk, number=order.number, status=order.status, reason=order.cancel_reason)
    )
    return order


def _own_order(ctx: UseCaseContext, order_id: UUID) -> Order:
    order = Order.objects.select_for_update().filter(pk=order_id, customer_id=_own_customer(ctx)).first()
    if order is None:
        raise Order.DoesNotExist
    return order


@use_case(public=True, audit="sales.order.cancel_by_customer")
def cancel_my_order(ctx: UseCaseContext, *, order_id: UUID, reason: str = "") -> Order:
    """§7.4 : le client annule sa commande tant qu'elle n'est que soumise."""
    order = _own_order(ctx, order_id)
    if order.status != OrderStatus.SUBMITTED:
        raise BusinessRuleViolation(
            "order_confirmed", "Commande déjà confirmée : contactez-nous pour l'annuler."
        )
    order.cancel_reason = (reason.strip() or "Annulée par le client")[:300]
    order.save(update_fields=["cancel_reason", "updated_at"])
    _release_all(ctx, order, f"Commande {order.number} annulée par le client")
    order.transition_to(OrderStatus.CANCELLED, ctx=ctx, reason=order.cancel_reason)
    ctx.emit(
        OrderClosed(order_id=order.pk, number=order.number, status=order.status, reason=order.cancel_reason)
    )
    return order


@use_case(public=True, audit="sales.quote.accept_by_customer")
def accept_my_quote(ctx: UseCaseContext, *, quote_id: UUID) -> Quote:
    """SAL-05 : acceptation depuis l'espace client, horodatée et tracée."""
    from apps.sales.services.selling import _accept

    quote = Quote.objects.select_for_update().filter(pk=quote_id, customer_id=_own_customer(ctx)).first()
    if quote is None:
        raise Quote.DoesNotExist
    return _accept(ctx, quote, by_customer=True, note="Acceptée en ligne par le client")


# --- Rétractation (SAL-16) --------------------------------------------------------------------


def withdrawal_applies(order: Order) -> bool:
    """Vente à distance : commande passée en ligne, et D-01 tranchée en ce sens.

    Tant que D-01 est en attente, la commande en ligne n'est qu'une demande confirmée par un
    commercial ; le parcours de rétractation reste prêt mais n'est pas ouvert.
    """
    if order.source != Order.Source.WEB or not core.is_gate_decided("D-01"):
        return False
    return bool(core.require_gate("D-01").get("distance_selling", False))


def withdrawal_status(order_id: UUID) -> tuple[bool, object, str]:
    """(ouverte, échéance, motif si fermée)."""
    order = Order.objects.get(pk=order_id)
    if not withdrawal_applies(order):
        return False, None, "La rétractation s'applique aux ventes conclues à distance."
    deadline = withdrawal_deadline(order_id)
    if deadline is None:
        return False, None, "Le délai court à compter du lendemain de la remise des articles."
    if time.business_date() > deadline:
        return False, deadline, f"Délai de rétractation dépassé depuis le {deadline:%d/%m/%Y}."
    if (
        CustomerReturn.objects.filter(order_id=order_id, reason="WITHDRAWAL")
        .exclude(status="REFUSED")
        .exists()
    ):
        return False, deadline, "Une demande de rétractation est déjà enregistrée."
    return True, deadline, ""


@use_case(public=True, audit="sales.withdrawal.request")
def request_withdrawal(
    ctx: UseCaseContext, *, order_id: UUID, quantities: dict[UUID, int], comment: str = ""
) -> CustomerReturn:
    """SAL-16 : formulaire de rétractation, échéance calculée, demande tracée."""
    order = _own_order(ctx, order_id)
    allowed, deadline, why = withdrawal_status(order.pk)
    if not allowed:
        raise BusinessRuleViolation("withdrawal_closed", why)
    lines = {k: (q, "RESTOCK") for k, q in quantities.items() if q and q > 0}
    ret = create_return.__wrapped__(ctx, order_id=order.pk, reason="WITHDRAWAL", lines=lines, comment=comment)
    ctx.emit(
        WithdrawalRequested(
            return_id=ret.pk, order_id=order.pk, number=order.number, deadline=deadline.isoformat()
        )
    )
    return ret


def order_id_for_holder(holder: str) -> UUID | None:
    """Commande d'une allocation (`sales.order_line:<id>`), pour l'alerte d'expiration."""
    prefix = HOLDER.format("")
    if not holder.startswith(prefix):
        return None
    try:
        line_id = UUID(holder[len(prefix) :])
    except ValueError:
        return None
    return OrderLine.objects.filter(pk=line_id).values_list("order_id", flat=True).first()
