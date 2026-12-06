"""Gestion du stock (SPEC §10.3, §5.7) : disponibilités, mouvements, ajustements, allocations, inventaires."""

from __future__ import annotations

from uuid import UUID

from django.contrib import messages
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from apps.backoffice import forms_catalog as f
from apps.backoffice.web.helpers import (
    EXPORT_LIMIT,
    export_filename,
    paginate,
    query_without,
    require,
    run,
    wants_xlsx,
)
from apps.catalog import api as catalog
from apps.core import spreadsheets
from apps.inventory import api as inventory
from apps.parts import api as parts

VIEW = "inventory.view_stock"
EDIT = "inventory.adjust_stock"


@require_GET
def stock_list(request: HttpRequest) -> HttpResponse:
    require(request.user, VIEW)
    q, kind, show = request.GET.get("q", "").strip(), request.GET.get("type", ""), request.GET.get("vue", "")
    export = wants_xlsx(request)
    products = catalog.staff_products(
        query=q, kind=kind if kind in ("VEHICLE", "PART") else "", limit=EXPORT_LIMIT if export else 500
    )
    stock = inventory.availability_for([p.id for p in products])
    rows = [(p, stock.get(p.id)) for p in products if p.status != "ARCHIVED"]
    if show == "alerte":
        rows = [
            (p, a)
            for p, a in rows
            if a and a.tracking == "BULK" and a.minimum_quantity and a.available <= a.minimum_quantity
        ]
    elif show == "rupture":
        rows = [(p, a) for p, a in rows if not a or a.available <= 0]
    if export:
        return _stock_xlsx(rows, with_costs=request.user.has_perm("catalog.view_costs"))
    page = paginate(request, rows)
    context = {
        "page": page,
        "q": q,
        "kind": kind,
        "show": show,
        "value": inventory.stock_value() if request.user.has_perm("catalog.view_costs") else None,
        "low_count": len(inventory.low_stock()),
        "base_query": query_without(request, "page"),
    }
    return render(request, "backoffice/stock/list.html", context)


def _stock_xlsx(rows, *, with_costs: bool) -> HttpResponse:
    header = [
        "reference_interne",
        "titre",
        "type",
        "publication",
        "stock physique",
        "réservé",
        "disponible",
        "seuil",
    ]
    if with_costs:
        header += ["coût moyen (PMP)", "valeur"]
    lines = []
    for p, a in rows:
        on_hand, allocated = (a.on_hand, a.allocated) if a else (0, 0)
        line = [
            p.sku,
            p.title,
            "Véhicule" if p.kind == "VEHICLE" else "Pièce",
            p.status_label,
            on_hand,
            allocated,
        ]
        line += [on_hand - allocated, a.minimum_quantity if a else 0]
        if with_costs:
            cost = a.average_cost if a else 0
            line += [cost, (on_hand * cost) if a else 0]
        lines.append(line)
    return spreadsheets.xlsx_response(export_filename("stock"), [("Stock", header, lines)])


@require_GET
def stock_product(request: HttpRequest, product_id: UUID) -> HttpResponse:
    require(request.user, VIEW)
    product = catalog.get_product(product_id)
    availability = inventory.availability_for([product_id]).get(product_id)
    tracking = (
        availability.tracking
        if availability
        else (
            "SERIAL" if product.kind == "VEHICLE" else parts.tracking_of([product_id]).get(product_id, "BULK")
        )
    )
    context = {
        "product": product,
        "availability": availability,
        "tracking": tracking,
        "movements": inventory.movements(product_id, limit=200),
        "allocations": inventory.allocations(product_id, active_only=False),
        "adjust_form": f.AdjustmentForm(initial={"reason": "INITIAL" if not availability else "INVENTORY"}),
        "minimum_form": f.MinimumForm(
            initial={"minimum_quantity": availability.minimum_quantity if availability else 0}
        ),
        "can_edit": request.user.has_perm(EDIT),
        "with_costs": request.user.has_perm("catalog.view_costs"),
    }
    return render(request, "backoffice/stock/product.html", context)


@require_POST
def stock_adjust(request: HttpRequest, product_id: UUID) -> HttpResponse:
    require(request.user, EDIT)
    form = f.AdjustmentForm(request.POST)
    if form.is_valid():
        d = form.cleaned_data
        if d["delta"] == 0:
            messages.error(request, "La variation ne peut pas être nulle.")
        else:
            run(
                request,
                inventory.adjust_stock,
                success="Mouvement enregistré dans le grand livre.",
                product_id=product_id,
                tracking=request.POST.get("tracking", "BULK"),
                delta=d["delta"],
                reason=d["reason"],
                comment=d["comment"],
                unit_cost=d["unit_cost"],
            )
    else:
        messages.error(request, "Motif et commentaire obligatoires (STK-05).")
    return redirect("backoffice:stock_product", product_id=product_id)


@require_POST
def stock_minimum(request: HttpRequest, product_id: UUID) -> HttpResponse:
    require(request.user, EDIT)
    form = f.MinimumForm(request.POST)
    if form.is_valid():
        run(
            request,
            inventory.set_minimum,
            success="Seuil enregistré.",
            product_id=product_id,
            tracking=request.POST.get("tracking", "BULK"),
            minimum_quantity=form.cleaned_data["minimum_quantity"],
        )
    return redirect("backoffice:stock_product", product_id=product_id)


@require_POST
def stock_correct(request: HttpRequest, product_id: UUID, movement_id: UUID) -> HttpResponse:
    require(request.user, EDIT)
    run(
        request,
        inventory.correct_movement,
        success="Mouvement contre-passé.",
        movement_id=movement_id,
        comment=request.POST.get("comment", "").strip(),
    )
    return redirect("backoffice:stock_product", product_id=product_id)


@require_POST
def allocation_release(request: HttpRequest, allocation_id: UUID) -> HttpResponse:
    require(request.user, EDIT)
    run(
        request,
        inventory.release_allocation,
        success="Allocation libérée.",
        allocation_id=allocation_id,
        reason=request.POST.get("reason", "").strip() or "Libération manuelle",
    )
    target = request.POST.get("next", "")
    return redirect(target if target.startswith("/gestion/") else "backoffice:stock")


@require_GET
def allocation_list(request: HttpRequest) -> HttpResponse:
    require(request.user, VIEW)
    items = inventory.allocations(active_only=True)
    products = catalog.products_by_ids({a.product_id for a in items}, with_images=False)
    return render(
        request,
        "backoffice/stock/allocations.html",
        {"rows": [(a, products.get(a.product_id)) for a in items], "can_edit": request.user.has_perm(EDIT)},
    )


@require_http_methods(["GET", "POST"])
def count_list(request: HttpRequest) -> HttpResponse:
    require(request.user, VIEW)
    form = f.CountOpenForm(request.POST or None)
    if request.method == "POST":
        require(request.user, EDIT)
        if form.is_valid():
            d = form.cleaned_data
            category_ids = catalog.category_ids_under(UUID(d["category_id"])) if d["category_id"] else None
            product_ids = parts.product_ids_for_brand(UUID(d["brand_id"])) if d["brand_id"] else None
            selection = [
                p.id
                for p in catalog.staff_products(
                    kind="PART", category_ids=category_ids, product_ids=product_ids, limit=5000
                )
            ]
            count, ok = run(
                request,
                inventory.open_count,
                form=form,
                success="Inventaire ouvert : saisissez les quantités comptées.",
                label=d["label"],
                product_ids=selection,
                scope={"category_id": d["category_id"], "brand_id": d["brand_id"]},
            )
            if ok:
                return redirect("backoffice:count_detail", count_id=count.pk)
    return render(
        request,
        "backoffice/stock/counts.html",
        {"counts": inventory.counts(), "form": form, "can_edit": request.user.has_perm(EDIT)},
    )


COUNT_COLUMNS = ("reference_interne", "titre", "attendu", "quantite_comptee")


def _count_sheet(count) -> HttpResponse:
    """Feuille de comptage : on la remplit (colonne « quantite_comptee ») puis on la réimporte."""
    lines = list(count.lines.all())
    products = catalog.products_by_ids([line.stock_item.product_id for line in lines], with_images=False)
    rows = sorted(
        (
            (p.sku, p.title, line.expected, line.counted)
            for line in lines
            if (p := products.get(line.stock_item.product_id))
        ),
        key=lambda r: r[1],
    )
    return spreadsheets.xlsx_response(
        export_filename(f"inventaire-{count.pk}"), [("Comptage", COUNT_COLUMNS, rows)]
    )


def _import_count_sheet(request: HttpRequest, count) -> None:
    """Tout ou rien : une seule ligne invalide et aucune quantité n'est enregistrée."""
    upload = request.FILES.get("file")
    if upload is None:
        messages.error(request, "Choisissez la feuille de comptage (Excel ou CSV).")
        return
    if upload.size > spreadsheets.MAX_BYTES:  # contrôlé avant toute lecture en mémoire
        messages.error(request, "Fichier trop volumineux (5 Mo au plus).")
        return
    try:
        table = spreadsheets.read_table(
            upload.read(), COUNT_COLUMNS, ("reference_interne", "quantite_comptee")
        )
    except spreadsheets.SpreadsheetError as exc:
        messages.error(request, str(exc))
        return
    lines = list(count.lines.all())
    products = catalog.products_by_ids([line.stock_item.product_id for line in lines], with_images=False)
    by_sku = {
        products[line.stock_item.product_id].sku: line.pk
        for line in lines
        if line.stock_item.product_id in products
    }
    counted, errors = {}, []
    for n, row in enumerate(table, start=2):
        raw = row.get("quantite_comptee", "")
        if raw == "":
            continue
        line_id = by_sku.get(row.get("reference_interne", ""))
        if line_id is None:
            errors.append(
                f"ligne {n} : référence « {row.get('reference_interne', '')} » absente de cet inventaire"
            )
        elif not raw.isdigit():
            errors.append(f"ligne {n} : quantité « {raw} » invalide (nombre entier positif attendu)")
        else:
            counted[line_id] = int(raw)
    if errors:
        shown = " ; ".join(errors[:5]) + (f" ; et {len(errors) - 5} autre(s)" if len(errors) > 5 else "")
        messages.error(request, f"Feuille refusée, rien n'a été enregistré : {shown}.")
        return
    if not counted:
        messages.error(request, "Aucune quantité comptée dans la feuille.")
        return
    _, ok = run(request, inventory.record_counts, count_id=count.pk, counted=counted)
    if ok:
        messages.success(
            request, f"{len(counted)} quantité(s) comptée(s) importée(s). Vérifiez les écarts, puis validez."
        )


@require_http_methods(["GET", "POST"])
def count_detail(request: HttpRequest, count_id: UUID) -> HttpResponse:
    require(request.user, VIEW)
    count = inventory.get_count(count_id)
    if request.method == "GET" and wants_xlsx(request):
        return _count_sheet(count)
    if request.method == "POST" and request.POST.get("action") == "import":
        require(request.user, EDIT)
        _import_count_sheet(request, count)
        return redirect("backoffice:count_detail", count_id=count_id)
    if request.method == "POST":
        require(request.user, EDIT)
        action = request.POST.get("action", "save")
        if action == "cancel":
            run(
                request,
                inventory.cancel_count,
                success="Inventaire annulé.",
                count_id=count_id,
                reason=request.POST.get("reason", "").strip() or "Annulé",
            )
        else:
            counted = {}
            for line in count.lines.all():
                raw = request.POST.get(f"line-{line.pk}", "").strip()
                if raw != "":
                    try:
                        counted[line.pk] = int(raw)
                    except ValueError:
                        messages.error(request, "Les quantités comptées sont des nombres entiers.")
                        return redirect("backoffice:count_detail", count_id=count_id)
            _, ok = run(request, inventory.record_counts, count_id=count_id, counted=counted)
            if ok and action == "validate":
                run(
                    request,
                    inventory.validate_count,
                    success="Inventaire validé : les écarts ont été ajustés.",
                    count_id=count_id,
                    comment=request.POST.get("comment", ""),
                )
            elif ok:
                messages.success(request, "Comptage enregistré.")
        return redirect("backoffice:count_detail", count_id=count_id)
    lines = list(count.lines.all())
    products = catalog.products_by_ids([line.stock_item.product_id for line in lines], with_images=False)
    rows = sorted(
        (
            (
                line,
                products.get(line.stock_item.product_id),
                None if line.counted is None else line.counted - line.expected,
            )
            for line in lines
        ),
        key=lambda r: r[1].title if r[1] else "",
    )
    return render(
        request,
        "backoffice/stock/count_detail.html",
        {"count": count, "rows": rows, "can_edit": request.user.has_perm(EDIT)},
    )
