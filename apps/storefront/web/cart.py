"""Panier et validation de commande (SPEC §10.1 `/panier/`, `/commande/`, SAL-01, SAL-08, SAL-10)."""

from __future__ import annotations

import secrets
from decimal import Decimal, InvalidOperation
from uuid import UUID, uuid4

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from apps.catalog import api as catalog
from apps.content import api as content
from apps.core import ratelimit
from apps.core.errors import BusinessRuleViolation
from apps.core.usecase import UseCaseContext, client_ip
from apps.identity import api as identity
from apps.parties import api as parties
from apps.sales import api as sales

SESSION_KEY = "cart_token"
CART_LIMIT, CART_WINDOW = 60, 60


def customer_id_for(request: HttpRequest, user=None) -> UUID | None:
    """Client rattaché au compte connecté ; rattachement à la volée si l'e-mail est vérifié (PTY-02)."""
    user = user or getattr(request, "user", None)
    if user is None or not user.is_authenticated or identity.is_active_staff(user):
        return None
    party_id = parties.party_id_for_user(user.pk)
    if party_id is None and identity.has_verified_email(user):
        ctx = UseCaseContext(actor=user, ip=client_ip(request))
        party_id = parties.attach_web_account(ctx, email_verified=True)
    return party_id


def merge_guest_cart(request: HttpRequest, customer_id: UUID) -> None:
    """Après connexion : le panier du visiteur (jeton conservé en session) rejoint celui du client."""
    token = request.session.get(SESSION_KEY)
    if token:
        sales.merge_session_cart(session_key=token, customer_id=customer_id)
        del request.session[SESSION_KEY]


def cart_owner(request: HttpRequest, *, create: bool = False) -> dict:
    """Le panier du client connecté, sinon celui de la session."""
    customer_id = customer_id_for(request)
    if customer_id:
        merge_guest_cart(request, customer_id)
        return {"session_key": None, "customer_id": customer_id}
    token = request.session.get(SESSION_KEY)
    if token is None and create:
        token = secrets.token_urlsafe(32)
        request.session[SESSION_KEY] = token
    return {"session_key": token, "customer_id": None}


def _back(request: HttpRequest, default: str) -> str:
    target = request.POST.get("next", "")
    if target and url_has_allowed_host_and_scheme(
        target, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    ):
        return target
    return default


def _quantity(raw: str, default: int = 1) -> int:
    try:
        return int(raw or default)
    except TypeError, ValueError:
        return default


@require_GET
def cart_page(request: HttpRequest) -> HttpResponse:
    view = sales.cart_view(**cart_owner(request))
    return render(request, "storefront/cart.html", {"cart": view})


@require_POST
def cart_add(request: HttpRequest) -> HttpResponse:
    if not ratelimit.hit(f"cart:{client_ip(request)}", limit=CART_LIMIT, window_seconds=CART_WINDOW):
        messages.error(request, "Trop d'actions en peu de temps : réessayez dans une minute.")
        return redirect("storefront:cart")
    product_id = catalog.product_id_by_sku(request.POST.get("sku", "")[:40])
    if product_id is None:
        messages.error(request, "Ce produit n'est plus en ligne.")
        return redirect(_back(request, reverse("storefront:parts")))
    try:
        quantity = sales.add_to_cart(
            **cart_owner(request, create=True),
            product_id=product_id,
            quantity=max(1, _quantity(request.POST.get("quantity"))),
        )
    except BusinessRuleViolation as exc:
        messages.error(request, exc.message)
        return redirect(_back(request, reverse("storefront:cart")))
    messages.success(request, f"Ajouté au panier ({quantity} dans votre panier).")
    return redirect(_back(request, reverse("storefront:cart")))


@require_POST
def cart_update(request: HttpRequest) -> HttpResponse:
    product_id = catalog.product_id_by_sku(request.POST.get("sku", "")[:40], public_only=False)
    if product_id is not None:
        quantity = 0 if "remove" in request.POST else _quantity(request.POST.get("quantity"), 0)
        try:
            sales.set_cart_quantity(**cart_owner(request), product_id=product_id, quantity=quantity)
        except BusinessRuleViolation as exc:
            messages.error(request, exc.message)
    if request.htmx:
        view = sales.cart_view(**cart_owner(request))
        return render(request, "storefront/cart.html#cart", {"cart": view})
    return redirect("storefront:cart")


@login_required
@require_http_methods(["GET", "POST"])
def checkout(request: HttpRequest) -> HttpResponse:
    """Validation : client connecté, e-mail vérifié, CGV acceptées (version tracée), prix recalculés."""
    if identity.is_active_staff(request.user):
        messages.error(request, "Un compte collaborateur ne passe pas de commande en ligne.")
        return redirect("storefront:cart")
    customer_id = customer_id_for(request)
    if customer_id is None:
        messages.error(request, "Confirmez votre adresse e-mail pour commander.")
        return redirect("account_email")
    merge_guest_cart(request, customer_id)
    cart = sales.cart_view(session_key=None, customer_id=customer_id)
    if not cart.lines:
        return redirect("storefront:cart")
    cgv = content.current_legal("CGV")
    customer = parties.customer(customer_id)
    billing = parties.default_address(customer_id, purpose="billing")
    errors: list[str] = []
    if request.method == "POST":
        try:
            expected = Decimal(request.POST.get("expected_total", ""))
            cgv_id = UUID(request.POST.get("cgv_version", ""))
        except InvalidOperation, ValueError:
            expected, cgv_id = None, None
        if request.POST.get("accept_cgv") != "on":
            errors.append("Acceptez les conditions générales de vente pour valider la commande.")
        elif expected is None or cgv_id is None:
            errors.append("Requête invalide : rechargez la page.")
        elif not customer.last_name and not customer.company_name:
            errors.append("Complétez votre nom dans votre profil avant de commander.")
        else:
            try:
                order = sales.submit_online_order(
                    UseCaseContext.from_request(request),
                    cgv_version_id=cgv_id,
                    idempotency_key=request.POST.get("idempotency_key", ""),
                    expected_total=expected,
                    notes=request.POST.get("notes", ""),
                )
            except BusinessRuleViolation as exc:
                errors.append(exc.message)
                cart = sales.cart_view(session_key=None, customer_id=customer_id)
            else:
                messages.success(
                    request,
                    f"Commande {order.number} enregistrée. Un conseiller la confirme rapidement ; "
                    "le stock vous est réservé en attendant.",
                )
                return redirect("account:order", number=order.number)
    context = {
        "cart": cart,
        "cgv": cgv,
        "customer": customer,
        "billing": billing,
        "errors": errors,
        "idempotency_key": request.POST.get("idempotency_key") or uuid4().hex,
        "notes": request.POST.get("notes", ""),
    }
    return render(request, "storefront/checkout.html", context, status=422 if errors else 200)
