"""Gestion des ventes (SPEC §10.3 `/gestion/tiers/`, `devis/`, `commandes/`, `executions/`, `retours/`)."""

from __future__ import annotations

from uuid import UUID, uuid4

from django.contrib import messages
from django.core.exceptions import ObjectDoesNotExist
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_GET, require_POST

from apps.backoffice import forms_sales as f
from apps.backoffice.web.helpers import (
    EXPORT_LIMIT,
    ctx,
    export_filename,
    paginate,
    query_without,
    require,
    run,
    wants_xlsx,
)
from apps.billing import api as billing
from apps.catalog import api as catalog
from apps.core import api as core
from apps.core import spreadsheets
from apps.core.errors import BusinessRuleViolation
from apps.core.templatetags.sbt import euros
from apps.parties import api as parties
from apps.sales import api as sales

VIEW_CUSTOMERS = "parties.view_customers"
VIEW_SALES = "sales.view_sales"
TABS = [
    ("backoffice:quotes", "Devis"),
    ("backoffice:orders", "Commandes"),
    ("backoffice:fulfillments", "Retraits et livraisons"),
    ("backoffice:returns", "Retours"),
]


def _int(raw) -> int:
    raw = (raw or "").strip()
    return int(raw) if raw.isdigit() else 0


def _product_id(sku: str) -> UUID:
    pid = catalog.product_id_by_sku(sku.strip(), public_only=False)
    if pid is None:
        raise BusinessRuleViolation("sku", f"Référence interne inconnue : « {sku} ».", field="sku")
    return pid


def or_404(fn, *args):
    try:
        return fn(*args)
    except ObjectDoesNotExist as exc:
        raise Http404 from exc


def _customer_or_404(party_id: UUID):
    return or_404(parties.customer, party_id)


# --- Tiers ------------------------------------------------------------------------------------


@require_GET
def customer_list(request: HttpRequest) -> HttpResponse:
    require(request.user, VIEW_CUSTOMERS)
    q, kind = request.GET.get("q", ""), request.GET.get("type", "")
    if wants_xlsx(request):
        return _customers_xlsx(request, parties.customers(query=q, kind=kind, limit=EXPORT_LIMIT))
    context = {
        "page": paginate(request, parties.customers(query=q, kind=kind)),
        "q": q,
        "kind": kind,
        "base_query": query_without(request, "page"),
        "form": f.CustomerForm(),
    }
    return render(request, "backoffice/sales/customers.html", context)


def _customers_xlsx(request: HttpRequest, items) -> HttpResponse:
    """Export de données personnelles en masse : tracé dans le journal d'accès (RGPD, art. 30)."""
    core.record_access(
        ctx(request), resource_type="export.clients", resource_id=str(len(items)), purpose="Export Excel"
    )
    header = [
        "nom", "type", "prenom", "nom_famille", "raison_sociale", "siret", "tva_intracom",
        "email", "telephone", "residence_fiscale", "creee_le",
    ]  # fmt: skip
    rows = [
        [
            c.display_name,
            c.kind_label,
            c.first_name,
            c.last_name,
            c.company_name,
            c.siret,
            c.vat_number,
            c.email,
            c.phone,
            c.fiscal_residence_label,
            c.created_at,
        ]  # fmt: skip
        for c in items
    ]
    return spreadsheets.xlsx_response(export_filename("clients"), [("Clients", header, rows)])


@require_POST
def customer_create(request: HttpRequest) -> HttpResponse:
    require(request.user, "parties.manage_customers")
    form = f.CustomerForm(request.POST)
    if form.is_valid():
        party, ok = run(request, parties.save_customer, form=form, **form.cleaned_data)
        if ok:
            messages.success(request, "Fiche client créée.")
            return redirect("backoffice:customer", party_id=party.pk)
    context = {
        "page": paginate(request, parties.customers()),
        "q": "",
        "kind": "",
        "base_query": "",
        "form": form,
        "open_form": True,
    }
    return render(request, "backoffice/sales/customers.html", context, status=422)


@require_GET
def customer_detail(request: HttpRequest, party_id: UUID) -> HttpResponse:
    require(request.user, VIEW_CUSTOMERS)
    c = _customer_or_404(party_id)
    see_sales = request.user.has_perm(VIEW_SALES)
    initial = {k: getattr(c, k) for k in f.CustomerForm.base_fields}
    context = {
        "c": c,
        "edit_form": f.CustomerForm(initial=initial),
        "address_form": f.AddressForm(),
        "consent_form": f.ConsentForm(),
        "identity_form": f.IdentityForm(),
        "addresses": parties.addresses(party_id),
        "consents": parties.consents(party_id),
        "identity": parties.identity_documents(party_id),
        "duplicates": parties.duplicates(party_id),
        "quotes": sales.quotes(customer_id=party_id, limit=50) if see_sales else [],
        "orders": sales.orders(customer_id=party_id, limit=50) if see_sales else [],
        "invoices": billing.invoices(customer_id=party_id, limit=50)
        if request.user.has_perm("billing.view_billing")
        else [],
    }
    return render(request, "backoffice/sales/customer_detail.html", context)


@require_POST
def customer_action(request: HttpRequest, party_id: UUID, action: str) -> HttpResponse:
    if action == "merge":
        require(request.user, "parties.merge_parties")
        run(
            request,
            parties.merge_parties,
            success="Fiches fusionnées : le doublon est archivé.",
            keep_id=party_id,
            merge_id=UUID(request.POST["merge_id"]),
        )
        return redirect("backoffice:customer", party_id=party_id)
    require(request.user, "parties.manage_customers")
    if action == "modifier":
        form = f.CustomerForm(request.POST)
        if form.is_valid():
            run(
                request,
                parties.save_customer,
                success="Fiche enregistrée.",
                party_id=party_id,
                expected_version=_int(request.POST.get("version")),
                **form.cleaned_data,
            )
        else:
            messages.error(request, "Vérifiez les champs de la fiche.")
    elif action == "adresse":
        form = f.AddressForm(request.POST)
        if form.is_valid():
            run(
                request,
                parties.save_address,
                success="Adresse enregistrée.",
                party_id=party_id,
                **form.cleaned_data,
            )
        else:
            messages.error(request, "Adresse, code postal et ville sont obligatoires.")
    elif action == "retirer-adresse":
        run(
            request,
            parties.remove_address,
            success="Adresse retirée.",
            party_id=party_id,
            address_id=UUID(request.POST["address_id"]),
        )
    elif action == "consentement":
        form = f.ConsentForm(request.POST)
        if form.is_valid():
            run(
                request,
                parties.record_consent,
                success="Consentement enregistré.",
                party_id=party_id,
                source="Agence",
                **form.cleaned_data,
            )
    elif action == "justificatif":
        form = f.IdentityForm(request.POST)
        if form.is_valid():
            run(
                request,
                parties.record_identity,
                success="Justificatif enregistré (chiffré).",
                party_id=party_id,
                **form.cleaned_data,
            )
        else:
            messages.error(request, "Type et numéro du justificatif sont obligatoires.")
    elif action in ("devis", "commande"):
        if action == "devis":
            require(request.user, "sales.manage_quotes")
            quote, ok = run(request, sales.create_quote, customer_id=party_id)
            if ok:
                return redirect("backoffice:quote", quote_id=quote.pk)
        else:
            require(request.user, "sales.create_order")
            order, ok = run(
                request,
                sales.create_order,
                customer_id=party_id,
                source=request.POST.get("source", "COUNTER"),
            )
            if ok:
                return redirect("backoffice:order", order_id=order.pk)
    else:
        raise Http404
    return redirect("backoffice:customer", party_id=party_id)


# --- Devis ------------------------------------------------------------------------------------


@require_GET
def quote_list(request: HttpRequest) -> HttpResponse:
    require(request.user, VIEW_SALES)
    status, q = request.GET.get("statut", ""), request.GET.get("q", "")
    items = sales.quotes(status=status, query=q)
    names = parties.customers_by_ids({x.customer_id for x in items})
    context = {
        "tabs": TABS,
        "page": paginate(request, [(x, names.get(x.customer_id)) for x in items]),
        "status": status,
        "q": q,
        "statuses": [("", "Tous"), *sales.choice_sets()["quote_status"]],
        "base_query": query_without(request, "page"),
    }
    return render(request, "backoffice/sales/quotes.html", context)


@require_GET
def quote_detail(request: HttpRequest, quote_id: UUID) -> HttpResponse:
    require(request.user, VIEW_SALES)
    quote = or_404(sales.quote, quote_id)
    context = {
        "tabs": TABS,
        "active": "backoffice:quotes",
        "quote": quote,
        "editable": quote.current.status == "DRAFT",
        "customer": parties.customer(quote.customer_id),
        "header_form": f.QuoteHeaderForm(
            initial={"valid_until": quote.current.valid_until, "terms": quote.current.terms}
        ),
        "line_form": f.LineForm(),
        "acceptance_form": f.AcceptanceForm(),
        "history": sales.history("quote", quote_id),
        "see_costs": request.user.has_perm("catalog.view_costs"),
        "orders": [
            o for o in sales.orders(customer_id=quote.customer_id, limit=50) if o.source_quote_id == quote.id
        ],
    }
    return render(request, "backoffice/sales/quote_detail.html", context)


def _line_kwargs(request: HttpRequest, form: f.LineForm) -> dict | None:
    d = form.cleaned_data
    try:
        pid = _product_id(d["sku"])
    except BusinessRuleViolation as exc:
        messages.error(request, exc.message)
        return None
    return {
        "product_id": pid,
        "quantity": d["quantity"],
        "unit_price": d["unit_price"],
        "discount_kind": d["discount_kind"] or "",
        "discount_value": d["discount_value"] or 0,
    }


@require_POST
def quote_action(request: HttpRequest, quote_id: UUID, action: str) -> HttpResponse:
    if action == "entete":
        require(request.user, "sales.manage_quotes")
        form = f.QuoteHeaderForm(request.POST)
        if form.is_valid():
            run(
                request,
                sales.update_quote,
                success="Devis enregistré.",
                quote_id=quote_id,
                **form.cleaned_data,
            )
        else:
            messages.error(request, "Indiquez une date de validité.")
    elif action == "ligne":
        require(request.user, "sales.manage_quotes")
        form = f.LineForm(request.POST)
        if not form.is_valid():
            messages.error(request, "Référence et quantité sont obligatoires.")
        elif (kwargs := _line_kwargs(request, form)) is not None:
            run(request, sales.set_quote_line, success="Ligne enregistrée.", quote_id=quote_id, **kwargs)
    elif action == "retirer-ligne":
        require(request.user, "sales.manage_quotes")
        run(request, sales.remove_quote_line, quote_id=quote_id, line_id=UUID(request.POST["line_id"]))
    elif action == "envoyer":
        require(request.user, "sales.send_quote")
        run(request, sales.send_quote, success="Devis envoyé : version figée, PDF généré.", quote_id=quote_id)
    elif action == "reviser":
        require(request.user, "sales.send_quote")
        run(request, sales.revise_quote, success="Nouvelle version en brouillon.", quote_id=quote_id)
    elif action == "accepter":
        require(request.user, "sales.record_acceptance")
        form = f.AcceptanceForm(request.POST, request.FILES)
        if form.is_valid():
            proof = form.cleaned_data["proof"]
            run(
                request,
                sales.record_acceptance,
                success="Acceptation enregistrée.",
                quote_id=quote_id,
                note=form.cleaned_data["note"],
                proof=proof.read() if proof else None,
                proof_name=proof.name if proof else "",
            )
    elif action == "refuser":
        require(request.user, "sales.send_quote")
        run(
            request,
            sales.decline_quote,
            success="Devis marqué refusé.",
            quote_id=quote_id,
            reason=request.POST.get("reason", ""),
        )
    elif action == "convertir":
        require(request.user, "sales.create_order")
        order, ok = run(
            request, sales.convert_quote, success="Commande créée et confirmée.", quote_id=quote_id
        )
        if ok:
            return redirect("backoffice:order", order_id=order.pk)
    else:
        raise Http404
    return redirect("backoffice:quote", quote_id=quote_id)


@require_GET
def quote_pdf(request: HttpRequest, version_id: UUID) -> HttpResponse:
    from apps.core.files import signed_private_url

    require(request.user, VIEW_SALES)
    stored = sales.quote_pdf(version_id)
    if stored is None:
        raise Http404
    return redirect(signed_private_url(stored))


# --- Commandes --------------------------------------------------------------------------------


@require_GET
def order_list(request: HttpRequest) -> HttpResponse:
    require(request.user, VIEW_SALES)
    status, q = request.GET.get("statut", "OPEN"), request.GET.get("q", "")
    export = wants_xlsx(request)
    items = sales.orders(status=status, query=q, **({"limit": EXPORT_LIMIT} if export else {}))
    names = parties.customers_by_ids({x.customer_id for x in items})
    with_billing = request.user.has_perm("billing.view_billing")
    paid = billing.paid_amounts(x.id for x in items) if with_billing else {}
    if export:
        return _orders_xlsx(items, names, paid, with_billing=with_billing)
    context = {
        "tabs": TABS,
        "page": paginate(request, [(x, names.get(x.customer_id), paid.get(x.id)) for x in items]),
        "status": status,
        "q": q,
        "statuses": [("OPEN", "En cours"), *sales.choice_sets()["order_status"], ("", "Toutes")],
        "base_query": query_without(request, "page"),
    }
    return render(request, "backoffice/sales/orders.html", context)


def _orders_xlsx(items, names, paid, *, with_billing: bool) -> HttpResponse:
    header = [
        "numero", "client", "origine", "statut", "execution", "mode_remise",
        "creee_le", "confirmee_le", "total_ht", "remises", "tva", "total_ttc",
    ]  # fmt: skip
    if with_billing:
        header += ["encaisse", "reste_a_encaisser"]
    rows = []
    for o in items:
        customer = names.get(o.customer_id)
        row = [
            o.number, customer.display_name if customer else "", o.source_label, o.status_label,
            o.fulfillment_status_label, o.fulfillment_method_label, o.created_at, o.confirmed_at,
            o.subtotal, o.discount_total, o.tax_total, o.total,
        ]  # fmt: skip
        if with_billing:
            cashed = paid.get(o.id) or 0
            row += [cashed, o.total - cashed]
        rows.append(row)
    return spreadsheets.xlsx_response(export_filename("commandes"), [("Commandes", header, rows)])


@require_GET
def order_detail(request: HttpRequest, order_id: UUID) -> HttpResponse:
    require(request.user, VIEW_SALES)
    order = or_404(sales.order, order_id)
    see_billing = request.user.has_perm("billing.view_billing")
    methods = core.sales_settings().payment_methods
    finance = billing.order_finance(order_id) if see_billing else None
    fulfillments = sales.fulfillments(order_id=order_id)
    payment_link = ""
    if see_billing and billing.online_payment_available() and finance and finance.balance > 0:
        payment_link = request.build_absolute_uri(
            reverse("storefront:payment", args=[billing.payment_token(order_id)])
        )
    context = {
        "tabs": TABS,
        "active": "backoffice:orders",
        "order": order,
        "customer": parties.customer(order.customer_id),
        "header_form": f.OrderHeaderForm(initial={"notes": order.notes}),
        "line_form": f.LineForm(),
        "history": sales.history("order", order_id),
        "fulfillments": fulfillments,
        "returns": sales.customer_returns(order_id=order_id),
        "return_form": f.ReturnForm(),
        "dispositions": sales.choice_sets()["disposition"],
        "see_costs": request.user.has_perm("catalog.view_costs"),
        "see_billing": see_billing,
        "finance": finance,
        "invoices": billing.invoices(order_id=order_id) if see_billing else [],
        "payments": billing.payments(order_id=order_id) if see_billing else [],
        "deposit_form": f.DepositForm(),
        "payment_form": f.PaymentForm(methods=methods, initial={"idempotency_key": uuid4().hex}),
        "methods_enabled": bool(methods),
        "payment_link": payment_link,
        "cgv_label": _cgv_label(order.cgv_version_id),
        "progress": sales.order_progress([order])[order.id],
        "next_step": _next_step(order, fulfillments, finance),
        "handover_form": _handover_form(order, finance.balance if finance else None),
    }
    return render(request, "backoffice/sales/order_detail.html", context)


def _handover_form(order, balance) -> f.HandOverForm:
    """BR-14 étendue à toute commande : le motif de dérogation n'apparaît que si la commande n'est pas soldée.

    `balance` inconnu (pas de droit de lecture de la facturation) : le champ reste, le service tranche.
    """
    form = f.HandOverForm()
    if balance is not None and balance <= 0:
        del form.fields["override_reason"]
    return form


def _next_step(order, fulfillments, finance) -> dict | None:
    """Encadré « Prochaine étape » : une seule action, dans l'ordre du parcours de la commande.

    `action` : `confirm`, `prepare`, `ready`, `hand_over`, `invoice` ou `pay` ; le gabarit vérifie les droits.
    """
    pickup = order.fulfillment_method == "PICKUP"
    balance = finance.balance if finance else None
    if order.status in ("DRAFT", "SUBMITTED"):
        return {
            "title": "Confirmer la commande",
            "text": "Vérifiez les articles et le client. La confirmation réserve les articles au client"
            + (" et l'en informe par e-mail." if order.status == "SUBMITTED" else "."),
            "action": "confirm",
        }
    if order.status != "CONFIRMED":
        return None
    open_items = [x for x in fulfillments if x.status in ("PLANNED", "READY")]
    ready = next((x for x in open_items if x.status == "READY"), None)
    if ready and balance and balance > 0:
        return {
            "title": "Encaisser avant la remise",
            "text": f"Il reste {euros(balance, '2')} à encaisser. "
            "La remise est possible une fois la commande soldée.",
            "action": "pay_before",
            "fulfillment": ready,
            "balance": balance,
        }
    if ready:
        return {
            "title": "Remettre la commande au client" if pickup else "Livrer la commande",
            "text": f"{ready.number} est prête. Indiquez qui reçoit les articles.",
            "action": "hand_over",
            "fulfillment": ready,
            "balance": balance,
        }
    if open_items:
        return {
            "title": "Préparer les articles",
            "text": f"Rassemblez les articles de {open_items[0].number}. Quand tout est prêt, "
            "prévenez le client : il reçoit un e-mail.",
            "action": "ready",
            "fulfillment": open_items[0],
        }
    if any(line.remaining_to_plan for line in order.lines):
        return {
            "title": "Lancer la préparation" + (" du retrait" if pickup else " de la livraison"),
            "text": "Choisissez les quantités à préparer dans la section « Préparation ».",
            "action": "prepare",
        }
    if finance and finance.invoiceable:
        return {
            "title": "Facturer les articles remis",
            "text": "Préparez la facture, puis émettez-la depuis sa page.",
            "action": "invoice",
        }
    if balance and balance > 0:
        return {
            "title": "Encaisser le règlement",
            "text": "La commande est remise et facturée ; il reste un montant à encaisser.",
            "action": "pay",
            "balance": balance,
        }
    return None


def _cgv_label(version_id) -> str:
    """SAL-10 : version des CGV acceptées par le client en ligne."""
    from apps.content import api as content

    if not version_id:
        return ""
    v = content.legal_version(version_id)
    return (
        f"CGV version {v.version_no} du {v.published_at:%d/%m/%Y}"
        if v.published_at
        else f"CGV v{v.version_no}"
    )


def _quantities(request: HttpRequest, prefix: str, line_ids) -> dict[UUID, int]:
    return {lid: q for lid in line_ids if (q := _int(request.POST.get(f"{prefix}-{lid}")))}


@require_POST
def order_action(request: HttpRequest, order_id: UUID, action: str) -> HttpResponse:
    if action == "notes":
        require(request.user, "sales.create_order")
        form = f.OrderHeaderForm(request.POST)
        if form.is_valid():
            run(
                request,
                sales.update_order,
                success="Commande enregistrée.",
                order_id=order_id,
                **form.cleaned_data,
            )
    elif action == "ligne":
        require(request.user, "sales.create_order")
        form = f.LineForm(request.POST)
        if not form.is_valid():
            messages.error(request, "Référence et quantité sont obligatoires.")
        elif (kwargs := _line_kwargs(request, form)) is not None:
            run(request, sales.set_order_line, success="Ligne enregistrée.", order_id=order_id, **kwargs)
    elif action == "retirer-ligne":
        require(request.user, "sales.create_order")
        run(request, sales.remove_order_line, order_id=order_id, line_id=UUID(request.POST["line_id"]))
    elif action == "confirmer":
        require(request.user, "sales.confirm_order")
        run(
            request, sales.confirm_order, success="Commande confirmée : articles réservés.", order_id=order_id
        )
    elif action == "rejeter":
        require(request.user, "sales.confirm_order")
        run(
            request,
            sales.reject_order,
            success="Commande rejetée : réservations libérées, client prévenu.",
            order_id=order_id,
            reason=request.POST.get("reason", ""),
        )
    elif action == "annuler":
        require(request.user, "sales.cancel_order", "sales.cancel_confirmed_order")
        run(
            request,
            sales.cancel_order,
            success="Commande annulée : réservations libérées.",
            order_id=order_id,
            reason=request.POST.get("reason", ""),
        )
    elif action == "preparer":
        require(request.user, "sales.prepare_fulfillment")
        order = sales.order(order_id)
        run(
            request,
            sales.plan_fulfillment,
            success="Préparation lancée. Prévenez le client quand les articles sont prêts.",
            order_id=order_id,
            quantities=_quantities(request, "x", [x.id for x in order.lines]),
        )
    elif action == "retour":
        require(request.user, "sales.manage_returns")
        order = sales.order(order_id)
        form = f.ReturnForm(request.POST)
        if form.is_valid():
            lines = {
                x.id: (q, request.POST.get(f"d-{x.id}", "RESTOCK"))
                for x in order.lines
                if (q := _int(request.POST.get(f"r-{x.id}")))
            }
            run(
                request,
                sales.create_return,
                success="Retour enregistré.",
                order_id=order_id,
                lines=lines,
                **form.cleaned_data,
            )
    elif action == "facturer":
        require(request.user, "billing.prepare_invoice")
        order = sales.order(order_id)
        invoice, ok = run(
            request,
            billing.prepare_invoice,
            success="Facture préparée en brouillon.",
            order_id=order_id,
            quantities=_quantities(request, "i", [x.id for x in order.lines]),
        )
        if ok:
            return redirect("backoffice:invoice", invoice_id=invoice.pk)
    elif action == "acompte":
        require(request.user, "billing.prepare_invoice")
        form = f.DepositForm(request.POST)
        if form.is_valid():
            invoice, ok = run(
                request,
                billing.prepare_deposit,
                success="Facture d'acompte préparée.",
                order_id=order_id,
                **form.cleaned_data,
            )
            if ok:
                return redirect("backoffice:invoice", invoice_id=invoice.pk)
        else:
            messages.error(request, "Montant d'acompte invalide.")
    elif action == "reglement":
        require(request.user, "billing.record_payment")
        form = f.PaymentForm(request.POST, methods=core.sales_settings().payment_methods)
        if form.is_valid():
            run(
                request,
                billing.record_payment,
                success="Règlement enregistré.",
                order_id=order_id,
                **form.cleaned_data,
            )
        else:
            messages.error(request, "Montant et moyen de paiement sont obligatoires.")
    else:
        raise Http404
    return redirect("backoffice:order", order_id=order_id)


# --- Retraits et livraisons ---------------------------------------------------------------------


@require_GET
def fulfillment_list(request: HttpRequest) -> HttpResponse:
    require(request.user, VIEW_SALES)
    status = request.GET.get("statut", "OPEN")
    context = {
        "tabs": TABS,
        "page": paginate(request, sales.fulfillments(status=status)),
        "status": status,
        "statuses": [("OPEN", "À traiter"), *sales.choice_sets()["fulfillment_status"], ("", "Toutes")],
        "base_query": query_without(request, "page"),
    }
    return render(request, "backoffice/sales/fulfillments.html", context)


@require_GET
def fulfillment_detail(request: HttpRequest, fulfillment_id: UUID) -> HttpResponse:
    require(request.user, VIEW_SALES)
    item = or_404(sales.fulfillment, fulfillment_id)
    order = sales.order(item.order_id)
    finance = billing.order_finance(order.id)
    context = {
        "tabs": TABS,
        "active": "backoffice:fulfillments",
        "f": item,
        "order": order,
        "customer": parties.customer(order.customer_id),
        "form": _handover_form(order, finance.balance if finance else None),
        "history": sales.history("fulfillment", fulfillment_id),
        "finance": finance,
    }
    return render(request, "backoffice/sales/fulfillment_detail.html", context)


@require_POST
def fulfillment_action(request: HttpRequest, fulfillment_id: UUID, action: str) -> HttpResponse:
    if action == "prete":
        require(request.user, "sales.prepare_fulfillment")
        run(
            request,
            sales.mark_ready,
            success="Commande prête : le client est prévenu par e-mail.",
            fulfillment_id=fulfillment_id,
        )
    elif action == "annuler":
        require(request.user, "sales.prepare_fulfillment")
        run(
            request,
            sales.cancel_fulfillment,
            success="Préparation annulée : les articles restent réservés à la commande.",
            fulfillment_id=fulfillment_id,
            reason=request.POST.get("reason", ""),
        )
    elif action == "remettre":
        require(request.user, "sales.hand_over")
        form = f.HandOverForm(request.POST)
        if form.is_valid():
            run(
                request,
                sales.hand_over,
                success="Remise enregistrée : stock sorti, coût figé.",
                fulfillment_id=fulfillment_id,
                **form.cleaned_data,
            )
        else:
            messages.error(request, "Indiquez le nom de la personne qui reçoit.")
    else:
        raise Http404
    if request.POST.get("retour") == "commande":  # action lancée depuis la page de la commande
        return redirect("backoffice:order", order_id=sales.fulfillment(fulfillment_id).order_id)
    return redirect("backoffice:fulfillment", fulfillment_id=fulfillment_id)


# --- Retours ----------------------------------------------------------------------------------


@require_GET
def return_list(request: HttpRequest) -> HttpResponse:
    require(request.user, VIEW_SALES)
    status = request.GET.get("statut", "")
    context = {
        "tabs": TABS,
        "page": paginate(request, sales.customer_returns(status=status)),
        "status": status,
        "statuses": [("", "Tous"), *sales.choice_sets()["return_status"]],
        "base_query": query_without(request, "page"),
    }
    return render(request, "backoffice/sales/returns.html", context)


@require_POST
def return_action(request: HttpRequest, return_id: UUID, action: str) -> HttpResponse:
    require(request.user, "sales.manage_returns")
    if action == "recevoir":
        run(
            request,
            sales.receive_return,
            success="Retour reçu : stock mis à jour, avoir préparé en brouillon pour la comptabilité.",
            return_id=return_id,
        )
    elif action == "clore":
        run(request, sales.close_return, success="Retour clos.", return_id=return_id)
    elif action == "refuser":
        run(
            request,
            sales.refuse_return,
            success="Retour refusé.",
            return_id=return_id,
            reason=request.POST.get("reason", ""),
        )
    else:
        raise Http404
    target = request.POST.get("next", "")
    if (
        target.startswith("/gestion/")
        and "//" not in target
        and url_has_allowed_host_and_scheme(target, None)
    ):
        return redirect(target)
    return redirect("backoffice:returns")
