"""Gestion des achats (SPEC §5.8, §10.3 `/gestion/achats/`) : fournisseurs, offres, commandes,
réceptions et frais d'approche, achats directs, retours fournisseurs."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from uuid import UUID

from django.contrib import messages
from django.db import transaction
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from apps.backoffice import forms_procurement as f
from apps.backoffice.web.helpers import ctx, paginate, query_without, require, run
from apps.catalog import api as catalog
from apps.core.errors import BusinessRuleViolation
from apps.inventory import api as inventory
from apps.parts import api as parts
from apps.procurement import api as procurement

VIEW = "procurement.view_procurement"
TABS = [
    ("backoffice:purchase_orders", "Commandes"),
    ("backoffice:receipts", "Réceptions"),
    ("backoffice:suppliers", "Fournisseurs"),
    ("backoffice:direct_purchases", "Achats directs"),
    ("backoffice:supplier_returns", "Retours"),
]


def _product_id(sku: str) -> UUID:
    pid = catalog.product_id_by_sku(sku, public_only=False)
    if pid is None:
        raise BusinessRuleViolation("sku", f"Référence interne inconnue : « {sku} ».", field="sku")
    return pid


def _products(ids) -> dict:
    return catalog.products_by_ids(list(ids), with_images=False)


# --- Commandes --------------------------------------------------------------------------------


@require_GET
def order_list(request: HttpRequest) -> HttpResponse:
    require(request.user, VIEW)
    status = request.GET.get("statut", "OPEN")
    context = {
        "tabs": TABS,
        "page": paginate(request, procurement.orders(status=status)),
        "status": status,
        "statuses": [("OPEN", "En cours"), *procurement.choice_sets()["order_status"], ("", "Toutes")],
        "base_query": query_without(request, "page"),
        "new_form": f.NewOrderForm(),
        "low_stock": len(inventory.low_stock()),
    }
    return render(request, "backoffice/procurement/orders.html", context)


@require_POST
def order_create(request: HttpRequest) -> HttpResponse:
    require(request.user, "procurement.manage_orders")
    if request.POST.get("source") == "alertes":
        order, ok = run(
            request, procurement.order_from_low_stock, supplier_id=UUID(request.POST["supplier_id"])
        )
        if ok and order is None:
            messages.info(request, "Aucun article sous le seuil n'est proposé par ce fournisseur (offres).")
            return redirect("backoffice:purchase_orders")
        if ok:
            messages.success(
                request, "Brouillon généré depuis les alertes de seuil : vérifiez les quantités."
            )
            return redirect("backoffice:purchase_order", order_id=order.pk)
        return redirect("backoffice:purchase_orders")
    form = f.NewOrderForm(request.POST)
    if form.is_valid():
        order, ok = run(
            request,
            procurement.create_order,
            supplier_id=UUID(form.cleaned_data["supplier_id"]),
            expected_at=form.cleaned_data["expected_at"],
        )
        if ok:
            return redirect("backoffice:purchase_order", order_id=order.pk)
    else:
        messages.error(request, "Choisissez un fournisseur.")
    return redirect("backoffice:purchase_orders")


@require_GET
def order_detail(request: HttpRequest, order_id: UUID) -> HttpResponse:
    require(request.user, VIEW)
    order = procurement.order(order_id)
    products = _products(line.product_id for line in order.lines)
    labels = dict(procurement.choice_sets()["order_status"])
    context = {
        "tabs": TABS,
        "order": order,
        "rows": [(line, products.get(line.product_id)) for line in order.lines],
        "history": [
            {
                "from_status": labels.get(h.from_status, h.from_status),
                "to_status": labels.get(h.to_status, h.to_status),
                "actor": (h.actor.get_full_name() or h.actor.email) if h.actor else "Système",
                "reason": h.reason,
                "at": h.created_at,
            }
            for h in procurement.order_history(order_id)
        ],
        "header_form": f.OrderHeaderForm(initial={"expected_at": order.expected_at, "notes": order.notes}),
        "line_form": f.OrderLineForm(),
        "receipts": procurement.receipts(purchase_order_id=order_id),
        "see_costs": request.user.has_perm("catalog.view_costs"),
    }
    return render(request, "backoffice/procurement/order_detail.html", context)


@require_POST
def order_action(request: HttpRequest, order_id: UUID, action: str) -> HttpResponse:
    if action == "modifier":
        require(request.user, "procurement.manage_orders")
        form = f.OrderHeaderForm(request.POST)
        if form.is_valid():
            run(
                request,
                procurement.update_order,
                success="Commande enregistrée.",
                order_id=order_id,
                expected_version=int(request.POST.get("version", 0)),
                **form.cleaned_data,
            )
    elif action == "ligne":
        require(request.user, "procurement.manage_orders")
        form = f.OrderLineForm(request.POST)
        if form.is_valid():
            d = form.cleaned_data
            try:
                pid = _product_id(d["sku"])
            except BusinessRuleViolation as exc:
                messages.error(request, exc.message)
            else:
                run(
                    request,
                    procurement.set_order_line,
                    success="Ligne enregistrée.",
                    order_id=order_id,
                    product_id=pid,
                    quantity=d["quantity"],
                    unit_price=d["unit_price"],
                )
        else:
            messages.error(request, "Référence, quantité et prix sont obligatoires.")
    elif action == "retirer-ligne":
        require(request.user, "procurement.manage_orders")
        run(
            request,
            procurement.remove_order_line,
            success="Ligne retirée.",
            order_id=order_id,
            line_id=UUID(request.POST["line_id"]),
        )
    elif action == "envoyer":
        require(request.user, "procurement.send_po")
        run(
            request,
            procurement.send_order,
            success="Commande envoyée : le bon de commande PDF est prêt.",
            order_id=order_id,
        )
    elif action == "annuler":
        require(request.user, "procurement.send_po")
        run(
            request,
            procurement.cancel_order,
            success="Commande annulée.",
            order_id=order_id,
            reason=request.POST.get("reason", ""),
        )
    elif action == "clore":
        require(request.user, "procurement.close_po")
        run(
            request,
            procurement.close_order,
            success="Commande close.",
            order_id=order_id,
            reason=request.POST.get("reason", ""),
        )
    elif action == "receptionner":
        require(request.user, "procurement.post_receipt")
        rate = request.POST.get("exchange_rate", "").replace(",", ".").strip()
        try:
            rate_value = Decimal(rate) if rate else None
        except InvalidOperation:
            rate_value = None
        receipt, ok = run(
            request, procurement.create_receipt, purchase_order_id=order_id, exchange_rate=rate_value
        )
        if ok:
            messages.success(
                request,
                "Réception préparée avec le reste à recevoir : saisissez les quantités réellement reçues.",
            )
            return redirect("backoffice:receipt", receipt_id=receipt.pk)
    else:
        raise Http404
    return redirect("backoffice:purchase_order", order_id=order_id)


@require_GET
def order_pdf(request: HttpRequest, order_id: UUID) -> HttpResponse:
    from apps.core.files import signed_private_url

    require(request.user, VIEW)
    stored = procurement.order_pdf(order_id)
    if stored is None:
        raise Http404
    return redirect(signed_private_url(stored))


# --- Réceptions -------------------------------------------------------------------------------


@require_GET
def receipt_list(request: HttpRequest) -> HttpResponse:
    require(request.user, VIEW)
    status = request.GET.get("statut", "")
    context = {
        "tabs": TABS,
        "page": paginate(request, procurement.receipts(status=status)),
        "status": status,
        "statuses": [("", "Toutes"), ("DRAFT", "Brouillons"), ("POSTED", "Validées")],
        "base_query": query_without(request, "page"),
        "new_form": f.NewReceiptForm(),
    }
    return render(request, "backoffice/procurement/receipts.html", context)


@require_POST
def receipt_create(request: HttpRequest) -> HttpResponse:
    require(request.user, "procurement.post_receipt")
    form = f.NewReceiptForm(request.POST)
    if form.is_valid():
        receipt, ok = run(
            request,
            procurement.create_receipt,
            supplier_id=UUID(form.cleaned_data["supplier_id"]),
            exchange_rate=form.cleaned_data["exchange_rate"],
        )
        if ok:
            return redirect("backoffice:receipt", receipt_id=receipt.pk)
    else:
        messages.error(request, "Choisissez un fournisseur.")
    return redirect("backoffice:receipts")


@require_GET
def receipt_detail(request: HttpRequest, receipt_id: UUID) -> HttpResponse:
    require(request.user, VIEW)
    receipt = procurement.receipt(receipt_id)
    see_costs = request.user.has_perm("catalog.view_costs")
    preview = {}
    if receipt.status == "DRAFT" and see_costs:
        try:
            preview = procurement.receipt_cost_preview(receipt_id)
        except BusinessRuleViolation as exc:
            messages.warning(request, exc.message)
    products = _products(line.product_id for line in receipt.lines)
    tracking = parts.tracking_of([line.product_id for line in receipt.lines])
    rows = []
    for line in receipt.lines:
        landed, unit_cost = preview.get(line.id, (line.allocated_landed_cost, line.unit_cost))
        rows.append(
            (line, products.get(line.product_id), tracking.get(line.product_id, "SERIAL"), landed, unit_cost)
        )
    context = {
        "tabs": TABS,
        "receipt": receipt,
        "rows": rows,
        "returnable": any(line.quantity > line.quantity_returned for line in receipt.lines),
        "see_costs": see_costs,
        "header_form": f.ReceiptHeaderForm(
            initial={
                "received_at": receipt.received_at,
                "exchange_rate": receipt.exchange_rate,
                "supplier_document": receipt.supplier_document,
                "payment_method": receipt.payment_method,
            }
        ),
        "line_form": f.ReceiptLineForm(),
        "landed_form": f.LandedCostForm(),
        "returns": procurement.supplier_returns(receipt_id=receipt_id),
    }
    return render(request, "backoffice/procurement/receipt_detail.html", context)


@require_POST
def receipt_action(request: HttpRequest, receipt_id: UUID, action: str) -> HttpResponse:
    if action == "entete":
        require(request.user, "procurement.post_receipt")
        form = f.ReceiptHeaderForm(request.POST)
        if form.is_valid():
            run(
                request,
                procurement.update_receipt,
                success="Réception enregistrée.",
                receipt_id=receipt_id,
                expected_version=int(request.POST.get("version", 0)),
                **form.cleaned_data,
            )
        else:
            messages.error(request, "Vérifiez la date et le taux de change.")
    elif action == "quantites":
        require(request.user, "procurement.post_receipt")
        receipt = procurement.receipt(receipt_id)
        with transaction.atomic():
            for line in receipt.lines:
                raw = request.POST.get(f"q-{line.id}", "").strip()
                ident = request.POST.get(f"id-{line.id}", line.identification)
                if raw and raw.isdigit() and int(raw) > 0:
                    _, ok = run(
                        request,
                        procurement.set_receipt_line,
                        receipt_id=receipt_id,
                        line_id=line.id,
                        quantity=int(raw),
                        identification=ident,
                    )
                    if not ok:
                        transaction.set_rollback(True)
                        break
                elif raw == "0":
                    run(request, procurement.remove_receipt_line, receipt_id=receipt_id, line_id=line.id)
            else:
                messages.success(request, "Quantités enregistrées.")
    elif action == "ligne":
        require(request.user, "procurement.post_receipt")
        form = f.ReceiptLineForm(request.POST)
        if form.is_valid():
            d = form.cleaned_data
            try:
                pid = _product_id(d["sku"])
            except BusinessRuleViolation as exc:
                messages.error(request, exc.message)
            else:
                run(
                    request,
                    procurement.set_receipt_line,
                    success="Ligne ajoutée.",
                    receipt_id=receipt_id,
                    product_id=pid,
                    quantity=d["quantity"],
                    unit_price=d["unit_price"],
                    identification=d["identification"],
                )
        else:
            messages.error(request, "Référence, quantité et prix sont obligatoires.")
    elif action == "retirer-ligne":
        require(request.user, "procurement.post_receipt")
        run(
            request,
            procurement.remove_receipt_line,
            success="Ligne retirée.",
            receipt_id=receipt_id,
            line_id=UUID(request.POST["line_id"]),
        )
    elif action == "frais":
        require(request.user, "procurement.manage_landed_costs")
        form = f.LandedCostForm(request.POST, request.FILES)
        if form.is_valid():
            d = form.cleaned_data
            upload = d.pop("document")
            run(
                request,
                procurement.add_landed_cost,
                success="Frais d'approche ajoutés.",
                receipt_id=receipt_id,
                document=upload.read() if upload else None,
                document_name=upload.name if upload else "",
                **d,
            )
        else:
            messages.error(request, "Indiquez la nature et le montant des frais.")
    elif action == "retirer-frais":
        require(request.user, "procurement.manage_landed_costs")
        run(
            request,
            procurement.remove_landed_cost,
            success="Frais retirés.",
            receipt_id=receipt_id,
            cost_id=UUID(request.POST["cost_id"]),
        )
    elif action == "valider":
        require(request.user, "procurement.post_receipt")
        run(
            request,
            procurement.post_receipt,
            success="Réception validée : stock et PMP à jour, registre complété pour l'occasion.",
            receipt_id=receipt_id,
        )
    elif action == "retour":
        require(request.user, "procurement.manage_returns")
        receipt = procurement.receipt(receipt_id)
        quantities = {}
        for line in receipt.lines:
            raw = request.POST.get(f"r-{line.id}", "").strip()
            if raw.isdigit() and int(raw) > 0:
                quantities[line.id] = int(raw)
        run(
            request,
            procurement.return_to_supplier,
            success="Retour fournisseur enregistré : stock sorti.",
            receipt_id=receipt_id,
            quantities=quantities,
            reason=request.POST.get("reason", ""),
        )
    else:
        raise Http404
    return redirect("backoffice:receipt", receipt_id=receipt_id)


# --- Fournisseurs et offres -------------------------------------------------------------------


@require_http_methods(["GET", "POST"])
def supplier_list(request: HttpRequest) -> HttpResponse:
    require(request.user, VIEW)
    form = f.SupplierForm(request.POST or None)
    if request.method == "POST":
        require(request.user, "procurement.manage_suppliers")
        if form.is_valid():
            supplier, ok = run(
                request,
                procurement.save_supplier,
                form=form,
                success="Fournisseur créé.",
                **form.cleaned_data,
            )
            if ok:
                return redirect("backoffice:supplier", supplier_id=supplier.pk)
    q = request.GET.get("q", "")
    context = {"tabs": TABS, "suppliers": procurement.suppliers(query=q), "q": q, "form": form}
    return render(
        request, "backoffice/procurement/suppliers.html", context, status=422 if form.errors else 200
    )


@require_http_methods(["GET", "POST"])
def supplier_detail(request: HttpRequest, supplier_id: UUID) -> HttpResponse:
    require(request.user, VIEW)
    supplier = procurement.supplier(supplier_id)
    initial = {
        k: getattr(supplier, k)
        for k in (
            "address",
            "supplier_type",
            "currency",
            "payment_terms_days",
            "usual_lead_time_days",
            "is_active",
            "notes",
        )
    }
    initial.update(
        company_name=supplier.name, siret=supplier.siret, email=supplier.email, phone=supplier.phone
    )
    form = f.SupplierForm(request.POST or None, initial=initial)
    offer_form = f.OfferForm(initial={"currency": supplier.currency})
    if request.method == "POST":
        require(request.user, "procurement.manage_suppliers")
        action = request.POST.get("action", "save")
        if action == "offer":
            offer_form = f.OfferForm(request.POST)
            if offer_form.is_valid():
                d = offer_form.cleaned_data
                try:
                    pid = _product_id(d.pop("sku"))
                except BusinessRuleViolation as exc:
                    messages.error(request, exc.message)
                else:
                    _, ok = run(
                        request,
                        procurement.save_offer,
                        success="Offre enregistrée.",
                        supplier_id=supplier_id,
                        product_id=pid,
                        **d,
                    )
                    if ok:
                        return redirect("backoffice:supplier", supplier_id=supplier_id)
        elif action == "delete-offer":
            run(
                request,
                procurement.delete_offer,
                success="Offre supprimée.",
                offer_id=UUID(request.POST["offer_id"]),
            )
            return redirect("backoffice:supplier", supplier_id=supplier_id)
        elif form.is_valid():
            _, ok = run(
                request,
                procurement.save_supplier,
                form=form,
                success="Fournisseur enregistré.",
                supplier_id=supplier_id,
                expected_version=int(request.POST.get("version", 0)),
                **form.cleaned_data,
            )
            if ok:
                return redirect("backoffice:supplier", supplier_id=supplier_id)
    offers = procurement.offers(supplier_id=supplier_id)
    products = _products(o.product_id for o in offers)
    context = {
        "tabs": TABS,
        "supplier": supplier,
        "form": form,
        "offer_form": offer_form,
        "offers": [(o, products.get(o.product_id)) for o in offers],
        "orders": procurement.orders(supplier_id=supplier_id, status="", limit=20),
    }
    return render(request, "backoffice/procurement/supplier_detail.html", context)


# --- Achats directs et retours ----------------------------------------------------------------


@require_GET
def direct_purchase_list(request: HttpRequest) -> HttpResponse:
    require(request.user, VIEW, "procurement.record_direct_purchase")
    items = procurement.direct_purchases()
    products = _products(i.product_id for i in items)
    context = {"tabs": TABS, "rows": [(i, products.get(i.product_id)) for i in items]}
    return render(request, "backoffice/procurement/direct_purchases.html", context)


@require_http_methods(["GET", "POST"])
def direct_purchase_create(request: HttpRequest) -> HttpResponse:
    """PRC-08 : la fiche (nouvelle pièce) et l'achat sont créés dans la même transaction."""
    require(request.user, "procurement.record_direct_purchase")
    form = f.DirectPurchaseForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        try:
            with transaction.atomic():
                if d["product_mode"] == "EXISTING":
                    product_id = _product_id(d["sku"])
                else:
                    part = parts.create_part(
                        ctx(request),
                        title=d["title"],
                        category_id=UUID(d["category_id"]),
                        list_price=d["list_price"] or 0,
                        data={
                            "condition": d["condition"],
                            "condition_grade": d["condition_grade"],
                            "tracking": "SERIAL",
                        },
                        unique_item=True,
                    )
                    product_id = part.product_id
                purchase = procurement.record_direct_purchase(
                    ctx(request),
                    kind=d["kind"],
                    product_id=product_id,
                    price=d["price"],
                    payment_method=d["payment_method"],
                    identification=d["identification"],
                    seller=form.seller(),
                    purchased_at=d["purchased_at"],
                )
        except BusinessRuleViolation as exc:
            form.add_error(exc.field if exc.field in form.fields else None, exc.message)
        else:
            messages.success(
                request,
                f"Achat enregistré : réception {purchase.receipt.number}"
                + (
                    ", inscrit au registre."
                    if purchase.register_entry_id
                    else " (bien neuf : pas d'inscription au registre)."
                ),
            )
            return redirect(
                "backoffice:direct_purchases"
                if request.user.has_perm(VIEW)
                else "backoffice:direct_purchase_create"
            )
    return render(
        request,
        "backoffice/procurement/direct_purchase_form.html",
        {"tabs": TABS, "form": form},
        status=422 if form.errors else 200,
    )


@require_GET
def supplier_return_list(request: HttpRequest) -> HttpResponse:
    require(request.user, VIEW)
    items = procurement.supplier_returns()
    products = _products(pid for r in items for pid, _, _ in r.lines)
    rows = [(r, [(products.get(pid), qty, cost) for pid, qty, cost in r.lines]) for r in items]
    context = {"tabs": TABS, "rows": rows, "see_costs": request.user.has_perm("catalog.view_costs")}
    return render(request, "backoffice/procurement/returns.html", context)
