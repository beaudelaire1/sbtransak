"""Espace client (SPEC §5.14, §10.2) : profil, adresses, favoris, devis, commandes, factures, données.

ACC-06 : chaque ressource est cherchée par son numéro ET le client connecté ; sinon 404.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from functools import wraps
from uuid import UUID

from django.contrib import messages
from django.contrib.auth import logout
from django.contrib.auth.decorators import login_required
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from apps.account import forms as f
from apps.billing import api as billing
from apps.catalog import api as catalog
from apps.core import api as core
from apps.core import time
from apps.core.errors import BusinessRuleViolation
from apps.core.files import signed_private_url
from apps.core.usecase import UseCaseContext
from apps.crm import api as crm
from apps.identity import api as identity
from apps.parties import api as parties
from apps.sales import api as sales


def customer_id_for(request: HttpRequest) -> UUID | None:
    user = request.user
    if not user.is_authenticated or identity.is_active_staff(user):
        return None
    party_id = parties.party_id_for_user(user.pk)
    if party_id is None and identity.has_verified_email(user):
        party_id = parties.attach_web_account(UseCaseContext.from_request(request), email_verified=True)
    return party_id


def customer_view(view: Callable) -> Callable:
    """Connexion exigée et client rattaché ; la vue reçoit `customer_id`."""

    @login_required
    @wraps(view)
    def wrapper(request: HttpRequest, *args, **kwargs):
        customer_id = customer_id_for(request)
        if customer_id is None:
            if identity.is_active_staff(request.user):
                messages.info(request, "Cet espace est réservé aux clients ; utilisez la gestion.")
                return redirect("account:home")
            messages.error(request, "Confirmez votre adresse e-mail pour accéder à votre espace client.")
            return redirect("account_email")
        return view(request, *args, customer_id=customer_id, **kwargs)

    return wrapper


def _ctx(request: HttpRequest) -> UseCaseContext:
    return UseCaseContext.from_request(request)


def _run(request: HttpRequest, fn: Callable, *, success: str = "", form=None, **kwargs):
    try:
        result = fn(_ctx(request), **kwargs)
    except BusinessRuleViolation as exc:
        if form is not None:
            form.add_error(exc.field if exc.field in form.fields else None, exc.message)
        else:
            messages.error(request, exc.message)
        return None, False
    if success:
        messages.success(request, success)
    return result, True


def _safe_next(request: HttpRequest, default: str) -> str:
    target = request.POST.get("next", "")
    if target and url_has_allowed_host_and_scheme(
        target, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    ):
        return target
    return default


# --- Tableau de bord --------------------------------------------------------------------------


@login_required
@require_GET
def home(request: HttpRequest) -> HttpResponse:
    customer_id = customer_id_for(request)
    context = {
        "is_staff_member": identity.is_active_staff(request.user),
        "customer_id": customer_id,
        "greeting_name": request.user.first_name,
    }
    if customer_id:
        c = parties.customer(customer_id)
        context["greeting_name"] = c.first_name or c.company_name or request.user.first_name
        orders = sales.customer_orders(customer_id)
        quotes = sales.customer_quotes(customer_id)
        context |= {
            "orders": orders[:5],
            "progress": sales.order_progress(orders[:5]),
            "open_orders": sum(1 for o in orders if o.status in ("SUBMITTED", "CONFIRMED")),
            "quotes_to_answer": sum(1 for q in quotes if q.status == "SENT"),
            "favorites": len(catalog.favorite_product_ids(request.user.pk)),
        }
    return render(request, "customer_account/home.html", context)


# --- Profil, alertes et adresses (ACC-01) -----------------------------------------------------


@customer_view
@require_http_methods(["GET", "POST"])
def profile(request: HttpRequest, customer_id: UUID) -> HttpResponse:
    c = parties.customer(customer_id)
    initial = {
        "first_name": c.first_name,
        "last_name": c.last_name,
        "company_name": c.company_name,
        "phone": c.phone,
        "fiscal_residence": c.fiscal_residence,
        "version": c.version,
    }
    alerts_initial = {
        "price_alerts": parties.current_consent(customer_id, "ALERT"),
        "marketing": parties.current_consent(customer_id, "EMAIL"),
    }
    form = f.ProfileForm(initial=initial, professional=c.is_professional)
    alerts = f.AlertsForm(initial=alerts_initial)
    status = 200
    if request.method == "POST" and request.POST.get("form") == "alerts":
        alerts = f.AlertsForm(request.POST)
        if alerts.is_valid():
            for channel, field, text in (
                ("ALERT", "price_alerts", f.ALERT_TEXT),
                ("EMAIL", "marketing", f.MARKETING_TEXT),
            ):
                wanted = alerts.cleaned_data[field]
                if wanted != alerts_initial[field]:
                    parties.set_my_consent(_ctx(request), channel=channel, granted=wanted, text=text)
            messages.success(request, "Préférences enregistrées.")
            return redirect("account:profile")
    elif request.method == "POST":
        form = f.ProfileForm(request.POST, professional=c.is_professional)
        if form.is_valid():
            data = form.cleaned_data
            _, ok = _run(
                request,
                parties.update_my_profile,
                success="Profil mis à jour.",
                form=form,
                expected_version=data["version"],
                first_name=data["first_name"],
                last_name=data["last_name"],
                phone=data["phone"],
                company_name=data.get("company_name", ""),
                fiscal_residence=data["fiscal_residence"],
            )
            if ok:
                return redirect("account:profile")
        status = 422
    return render(
        request,
        "customer_account/profile.html",
        {"form": form, "alerts": alerts, "customer": c},
        status=status,
    )


@customer_view
@require_http_methods(["GET", "POST"])
def addresses(request: HttpRequest, customer_id: UUID, address_id: UUID | None = None) -> HttpResponse:
    items = parties.addresses(customer_id)
    editing = None
    if address_id is not None:
        editing = next((a for a in items if a.id == address_id), None)
        if editing is None:
            raise Http404
    initial = (
        {
            "label": editing.label,
            "line1": editing.line1,
            "line2": editing.line2,
            "postal_code": editing.postal_code,
            "city": editing.city,
            "country": editing.country,
            "is_default_billing": editing.is_default_billing,
            "is_default_delivery": editing.is_default_delivery,
        }
        if editing
        else {"country": "France"}
    )
    form = f.AddressForm(request.POST or None, initial=initial)
    if request.method == "POST" and form.is_valid():
        _, ok = _run(
            request,
            parties.save_my_address,
            success="Adresse enregistrée.",
            form=form,
            address_id=address_id,
            **form.cleaned_data,
        )
        if ok:
            return redirect("account:addresses")
    status = 422 if request.method == "POST" else 200
    return render(
        request,
        "customer_account/addresses.html",
        {"items": items, "form": form, "editing": editing},
        status=status,
    )


@customer_view
@require_POST
def address_remove(request: HttpRequest, customer_id: UUID, address_id: UUID) -> HttpResponse:
    if not any(a.id == address_id for a in parties.addresses(customer_id)):
        raise Http404
    _run(request, parties.remove_my_address, success="Adresse supprimée.", address_id=address_id)
    return redirect("account:addresses")


# --- Favoris (ACC-04) -------------------------------------------------------------------------


@login_required
@require_http_methods(["GET", "POST"])
def favorites(request: HttpRequest) -> HttpResponse:
    if request.method == "POST":
        product_id = catalog.product_id_by_sku(request.POST.get("sku", "")[:40], public_only=False)
        if product_id is None:
            raise Http404
        if request.POST.get("action") == "remove":
            catalog.remove_favorite(_ctx(request), product_id=product_id)
            messages.success(request, "Retiré de vos favoris.")
        else:
            _run(request, catalog.add_favorite, success="Ajouté à vos favoris.", product_id=product_id)
        return redirect(_safe_next(request, reverse("account:favorites")))
    ids = catalog.favorite_product_ids(request.user.pk)
    products = catalog.products_by_ids(ids)
    items = [products[i] for i in ids if i in products]
    customer_id = customer_id_for(request)
    alerts_on = bool(customer_id and parties.current_consent(customer_id, "ALERT"))
    return render(request, "customer_account/favorites.html", {"items": items, "alerts_on": alerts_on})


# --- Demandes, devis, commandes (ACC-02) ------------------------------------------------------


@customer_view
@require_GET
def requests_page(request: HttpRequest, customer_id: UUID) -> HttpResponse:
    return render(
        request, "customer_account/requests.html", {"items": crm.inquiries_for_party(customer_id, limit=100)}
    )


@customer_view
@require_GET
def quote_list(request: HttpRequest, customer_id: UUID) -> HttpResponse:
    return render(request, "customer_account/quotes.html", {"items": sales.customer_quotes(customer_id)})


@customer_view
@require_http_methods(["GET", "POST"])
def quote_detail(request: HttpRequest, customer_id: UUID, number: str) -> HttpResponse:
    quote = sales.customer_quote(number, customer_id)
    if quote is None:
        raise Http404
    if request.method == "POST":
        _run(
            request,
            sales.accept_my_quote,
            success="Devis accepté. Un conseiller prépare votre commande.",
            quote_id=quote.id,
        )
        return redirect("account:quote", number=number)
    can_accept = quote.status == "SENT" and quote.current.valid_until >= time.business_date()
    return render(request, "customer_account/quote_detail.html", {"quote": quote, "can_accept": can_accept})


@customer_view
@require_GET
def quote_pdf(request: HttpRequest, customer_id: UUID, number: str, version_no: int) -> HttpResponse:
    stored = sales.customer_quote_pdf(number, version_no, customer_id)
    if stored is None:
        raise Http404
    return redirect(signed_private_url(stored))


@customer_view
@require_GET
def order_list(request: HttpRequest, customer_id: UUID) -> HttpResponse:
    items = sales.customer_orders(customer_id)
    paid = billing.paid_amounts([o.id for o in items])
    context = {"items": items, "paid": paid, "progress": sales.order_progress(items)}
    return render(request, "customer_account/orders.html", context)


def _payment_url(order_id: UUID) -> str:
    if not billing.online_payment_available() or billing.amount_due_online(order_id) <= 0:
        return ""
    return reverse("storefront:payment", args=[billing.payment_token(order_id)])


@customer_view
@require_GET
def order_detail(request: HttpRequest, customer_id: UUID, number: str) -> HttpResponse:
    order = sales.customer_order(number, customer_id)
    if order is None:
        raise Http404
    finance = billing.order_finance(order.id) if order.status in ("CONFIRMED", "COMPLETED") else None
    withdrawal_open, deadline, withdrawal_note = sales.withdrawal_status(order.id)
    context = {
        "order": order,
        "finance": finance,
        "progress": sales.order_progress([order])[order.id],
        "invoices": [i for i in billing.customer_invoices(customer_id) if i.order_id == order.id],
        "returns": sales.customer_returns_for_order(order.id),
        "payment_url": _payment_url(order.id) if finance and finance.balance > 0 else "",
        "withdrawal_open": withdrawal_open,
        "withdrawal_deadline": deadline,
        "withdrawal_note": withdrawal_note if order.source == "WEB" else "",
    }
    return render(request, "customer_account/order_detail.html", context)


@customer_view
@require_POST
def order_cancel(request: HttpRequest, customer_id: UUID, number: str) -> HttpResponse:
    order = sales.customer_order(number, customer_id)
    if order is None:
        raise Http404
    _run(
        request,
        sales.cancel_my_order,
        success="Commande annulée. Les articles sont remis en vente.",
        order_id=order.id,
        reason=request.POST.get("reason", ""),
    )
    return redirect("account:order", number=number)


@customer_view
@require_http_methods(["GET", "POST"])
def withdrawal(request: HttpRequest, customer_id: UUID, number: str) -> HttpResponse:
    """SAL-16 : formulaire de rétractation (quantités remises, échéance affichée)."""
    order = sales.customer_order(number, customer_id)
    if order is None:
        raise Http404
    allowed, deadline, why = sales.withdrawal_status(order.id)
    lines = [x for x in order.lines if x.delivered - x.returned > 0]
    errors: list[str] = []
    if request.method == "POST" and allowed:
        quantities = {}
        for line in lines:
            try:
                q = int(request.POST.get(f"q-{line.id}", "0") or 0)
            except ValueError:
                q = 0
            if q > 0:
                quantities[line.id] = min(q, line.delivered - line.returned)
        if not quantities:
            errors.append("Indiquez au moins un article.")
        else:
            ret, ok = _run(
                request,
                sales.request_withdrawal,
                order_id=order.id,
                quantities=quantities,
                comment=request.POST.get("comment", "")[:2000],
            )
            if ok:
                messages.success(
                    request, f"Rétractation enregistrée (dossier {ret.number}). Un accusé vous est envoyé."
                )
                return redirect("account:order", number=number)
    context = {
        "order": order,
        "lines": lines,
        "allowed": allowed,
        "deadline": deadline,
        "why": why,
        "errors": errors,
    }
    return render(request, "customer_account/withdrawal.html", context, status=422 if errors else 200)


# --- Factures et règlements (ACC-02, ACC-03) --------------------------------------------------


@customer_view
@require_GET
def invoice_list(request: HttpRequest, customer_id: UUID) -> HttpResponse:
    context = {
        "invoices": billing.customer_invoices(customer_id),
        "payments": billing.customer_payments(customer_id),
    }
    return render(request, "customer_account/invoices.html", context)


@customer_view
@require_GET
def invoice_pdf(request: HttpRequest, customer_id: UUID, number: str) -> HttpResponse:
    """ACC-03 : URL signée de courte durée, après contrôle d'appartenance."""
    stored = billing.customer_invoice_pdf(number, customer_id)
    if stored is None:
        raise Http404
    return redirect(signed_private_url(stored))


# --- Données personnelles (ACC-05) ------------------------------------------------------------


@login_required
@require_http_methods(["GET", "POST"])
def personal_data(request: HttpRequest) -> HttpResponse:
    customer_id = customer_id_for(request)
    if request.GET.get("format") == "json":
        return _export(request, customer_id)
    form = f.CloseAccountForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        _, ok = _run(
            request, identity.close_own_account, form=form, confirm_email=form.cleaned_data["confirm_email"]
        )
        if ok:
            catalog.forget_favorites(request.user.pk)
            logout(request)
            messages.success(
                request,
                "Votre compte est fermé. Les documents de vente et factures restent conservés "
                "pour leur durée légale ; le reste de vos données est effacé par nos soins.",
            )
            return redirect("storefront:home")
    return render(
        request,
        "customer_account/data.html",
        {"form": form, "is_staff_member": identity.is_active_staff(request.user)},
        status=422 if request.method == "POST" else 200,
    )


def _export(request: HttpRequest, customer_id: UUID | None) -> HttpResponse:
    user = request.user
    data = {
        "export": {"date": time.now().isoformat(), "emetteur": core.business_info().trade_name},
        "compte": {
            "email": user.email,
            "prenom": user.first_name,
            "nom": user.last_name,
            "inscrit_le": user.date_joined.isoformat(),
            "derniere_connexion": user.last_login.isoformat() if user.last_login else None,
        },
        "favoris": [
            {"reference": p.sku, "produit": p.title}
            for p in catalog.products_by_ids(
                catalog.favorite_product_ids(user.pk), with_images=False
            ).values()
        ],
    }
    if customer_id:
        data["client"] = parties.personal_data(customer_id)
        data["demandes"] = [
            {"date": i.created_at.isoformat(), "type": i.kind_label, "objet": i.subject, "message": i.message}
            for i in crm.inquiries_for_party(customer_id, limit=500)
        ]
        data["devis"] = [
            {"numero": q.number, "statut": q.status_label, "total": str(q.current.total)}
            for q in sales.customer_quotes(customer_id)
        ]
        data["commandes"] = [
            {
                "numero": o.number,
                "date": o.created_at.isoformat(),
                "statut": o.status_label,
                "total": str(o.total),
            }
            for o in sales.customer_orders(customer_id)
        ]
        data["factures"] = [
            {"numero": i.number, "type": i.kind_label, "date": str(i.issue_date), "total": str(i.total)}
            for i in billing.customer_invoices(customer_id)
        ]
        data["reglements"] = [
            {"date": p.received_at.isoformat(), "montant": str(p.amount), "moyen": p.method_label}
            for p in billing.customer_payments(customer_id)
        ]
    response = HttpResponse(
        json.dumps(data, ensure_ascii=False, indent=2), content_type="application/json; charset=utf-8"
    )
    response["Content-Disposition"] = f'attachment; filename="mes-donnees-{time.business_date()}.json"'
    response["Cache-Control"] = "no-store"
    return response
