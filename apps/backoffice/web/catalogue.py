"""Gestion du catalogue (SPEC §10.3) : véhicules, pièces, catégories, marques, promotions,
référentiel et compatibilités. Chaque vue vérifie sa permission ; chaque écriture passe par un cas d'usage.
"""

from __future__ import annotations

from uuid import UUID

from django.contrib import messages
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from apps.autodata import api as autodata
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
from apps.vehicles import api as vehicles

VIEW = "catalog.view_product"
EDIT = "catalog.change_product"


def _back(request: HttpRequest, default: str) -> HttpResponse:
    target = request.POST.get("next") or request.GET.get("next") or ""
    if target.startswith("/gestion/") and url_has_allowed_host_and_scheme(
        target, allowed_hosts={request.get_host()}
    ):
        return redirect(target)
    return redirect(default)


# --- Véhicules -------------------------------------------------------------------------------


@require_GET
def vehicle_list(request: HttpRequest) -> HttpResponse:
    require(request.user, VIEW)
    q, lifecycle, status = (
        request.GET.get("q", "").strip(),
        request.GET.get("cycle", ""),
        request.GET.get("statut", ""),
    )
    if wants_xlsx(request):
        return _vehicles_xlsx(request, vehicles.staff_list(q=q, lifecycle=lifecycle, status=status))
    page = paginate(request, vehicles.staff_list(q=q, lifecycle=lifecycle, status=status))
    rows = vehicles.staff_cards(page.object_list)
    stock = inventory.availability_for([c.product_id for c, _ in rows])
    context = {
        "page": page,
        "rows": [(card, v, stock.get(card.product_id)) for card, v in rows],
        "q": q,
        "lifecycle": lifecycle,
        "status": status,
        "lifecycles": list(vehicles.Lifecycle.choices),
        "statuses": catalog.choice_sets()["status"],
        "base_query": query_without(request, "page"),
    }
    return render(request, "backoffice/catalogue/vehicle_list.html", context)


def _availability_label(a) -> str:
    if a is None or a.on_hand <= 0:
        return "Vendu" if a and a.sold else "Hors stock"
    return "Réservé" if a.allocated else "Disponible"


def _vehicles_xlsx(request: HttpRequest, queryset) -> HttpResponse:
    """Liste filtrée des véhicules ; coût de revient seulement avec `catalog.view_costs`."""
    rows = vehicles.staff_cards(queryset[:EXPORT_LIMIT])
    ids = [c.product_id for c, _ in rows]
    stock, products = inventory.availability_for(ids), catalog.products_by_ids(ids, with_images=False)
    lifecycles = dict(vehicles.Lifecycle.choices)
    with_costs = request.user.has_perm("catalog.view_costs")
    header = ["reference_interne", "titre", "marque", "modèle", "version", "année", "kilométrage", "énergie"]
    header += ["boîte", "état", "VIN", "cycle", "publication", "disponibilité", "prix", "prix remisé"]
    header += ["coût de revient"] if with_costs else []
    lines = []
    for card, v in rows:
        p, a = products.get(card.product_id), stock.get(card.product_id)
        line = [
            p.sku if p else "",
            card.title,
            card.make_name,
            card.model_name,
            card.version_label,
            card.year,
        ]
        line += [card.mileage_km, card.fuel_label, card.gearbox_label, card.condition_label, v.vin]
        line += [lifecycles.get(card.lifecycle, card.lifecycle), p.status_label if p else ""]
        line += [_availability_label(a), card.list_price, card.effective_price]
        line += [a.average_cost if a else None] if with_costs else []
        lines.append(line)
    return spreadsheets.xlsx_response(export_filename("vehicules"), [("Véhicules", header, lines)])


@require_http_methods(["GET", "POST"])
def vehicle_create(request: HttpRequest) -> HttpResponse:
    require(request.user, EDIT)
    form = f.VehicleForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        vehicle, ok = run(
            request,
            vehicles.create_vehicle,
            form=form,
            success="Véhicule créé. Ajoutez les photos et le prix d'achat.",
            title=d["title"],
            category_id=d["category_id"],
            description=d["description"],
            list_price=d["list_price"] or 0,
            data=form.data_dict(),
            feature_ids=d["feature_ids"],
        )
        if ok:
            return redirect("backoffice:vehicle_detail", vehicle_id=vehicle.pk)
    return render(
        request, "backoffice/catalogue/vehicle_form.html", {"form": form}, status=422 if form.errors else 200
    )


def _vehicle_initial(view: vehicles.VehicleStaffView) -> dict:
    d, card, p = view.detail, view.detail.card, view.detail.product
    return {
        "title": p.title,
        "category_id": str(p.category_id or ""),
        "description": p.description,
        "tax_category": p.tax_category,
        "slug": p.slug,
        "model_id": str(d.model_id),
        "configuration_id": str(d.configuration_id or ""),
        "version_label": card.version_label,
        "condition": card.condition,
        "vin": view.vin,
        "registration_number": view.registration_number,
        "year": card.year,
        "first_registration_date": d.first_registration_date,
        "mileage_km": card.mileage_km,
        "fuel_type": view.fuel_type,
        "gearbox": view.gearbox,
        "transmission": view.transmission,
        "body_type": view.body_type,
        "exterior_color": d.exterior_color,
        "interior_color": d.interior_color,
        "doors": d.doors,
        "seats": d.seats,
        "power_hp": card.power_hp,
        "fiscal_power": d.fiscal_power,
        "commercial_warranty_months": card.commercial_warranty_months,
        "commercial_warranty_terms": d.commercial_warranty_terms,
        "feature_ids": [str(i) for i in d.feature_ids],
    }


@require_http_methods(["GET", "POST"])
def vehicle_detail(request: HttpRequest, vehicle_id: UUID) -> HttpResponse:
    require(request.user, VIEW)
    with_costs = request.user.has_perm("catalog.view_costs")
    view = vehicles.staff_view(vehicle_id, with_costs=with_costs)
    form = f.VehicleForm(request.POST or None, initial=_vehicle_initial(view))
    if request.method == "POST":
        require(request.user, EDIT)
        if form.is_valid():
            d = form.cleaned_data
            _, ok = run(
                request,
                vehicles.update_vehicle,
                form=form,
                success="Fiche enregistrée.",
                vehicle_id=vehicle_id,
                expected_version=int(request.POST.get("version", 0)),
                product_version=int(request.POST.get("product_version", 0)),
                title=d["title"],
                category_id=d["category_id"],
                description=d["description"],
                tax_category=d["tax_category"],
                slug=d["slug"] or view.detail.product.slug,
                data=form.data_dict(),
                feature_ids=d["feature_ids"],
            )
            if ok:
                return redirect("backoffice:vehicle_detail", vehicle_id=vehicle_id)
    product = view.detail.product
    context = {
        "view": view,
        "product": product,
        "form": form,
        "price_form": f.PriceForm(initial={"list_price": product.list_price}),
        "image_form": f.ImageUploadForm(),
        "cost_form": f.CostLineForm(),
        "reason_form": f.ReasonForm(),
        "with_costs": with_costs,
        "margin": (view.detail.card.effective_price - view.cost_price)
        if with_costs and view.cost_price
        else None,
        "stock": inventory.availability_for([product.id]).get(product.id),
        "publication_problems": catalog.publication_problems(product.id)
        if product.status != "PUBLISHED"
        else [],
        "movements": inventory.movements(product.id, limit=20)
        if request.user.has_perm("inventory.view_stock")
        else None,
    }
    return render(
        request, "backoffice/catalogue/vehicle_detail.html", context, status=422 if form.errors else 200
    )


@require_POST
def vehicle_cost_add(request: HttpRequest, vehicle_id: UUID) -> HttpResponse:
    require(request.user, "catalog.manage_costs")
    form = f.CostLineForm(request.POST)
    if form.is_valid():
        run(
            request,
            vehicles.add_cost_line,
            success="Ligne de coût ajoutée.",
            vehicle_id=vehicle_id,
            **form.cleaned_data,
        )
    else:
        messages.error(request, "Ligne de coût invalide : vérifiez la nature et le montant.")
    return redirect("backoffice:vehicle_detail", vehicle_id=vehicle_id)


@require_POST
def vehicle_cost_remove(request: HttpRequest, vehicle_id: UUID, line_id: UUID) -> HttpResponse:
    require(request.user, "catalog.manage_costs")
    run(request, vehicles.remove_cost_line, success="Ligne de coût supprimée.", line_id=line_id)
    return redirect("backoffice:vehicle_detail", vehicle_id=vehicle_id)


VEHICLE_ACTIONS = {
    "pret": (vehicles.mark_ready, "Véhicule prêt à la vente.", False),
    "preparation": (vehicles.back_to_preparation, "Véhicule remis en préparation et dépublié.", True),
    "retirer": (vehicles.withdraw, "Véhicule retiré de la vente.", True),
    "restaurer": (vehicles.restore, "Véhicule remis en préparation.", True),
}


@require_POST
def vehicle_transition(request: HttpRequest, vehicle_id: UUID, action: str) -> HttpResponse:
    require(request.user, "vehicles.mark_ready", "vehicles.withdraw")
    fn, message, needs_reason = VEHICLE_ACTIONS.get(action, (None, "", False))
    if fn is None:
        messages.error(request, "Action inconnue.")
    elif needs_reason:
        run(
            request,
            fn,
            success=message,
            vehicle_id=vehicle_id,
            reason=request.POST.get("reason", "").strip() or "Sans motif",
        )
    else:
        run(request, fn, success=message, vehicle_id=vehicle_id)
    return redirect("backoffice:vehicle_detail", vehicle_id=vehicle_id)


# --- Actions communes aux produits ------------------------------------------------------------


def _detail_url(product_id: UUID) -> str:
    from django.urls import reverse

    vid = vehicles.vehicle_id_for_product(product_id)
    if vid:
        return reverse("backoffice:vehicle_detail", kwargs={"vehicle_id": vid})
    pid = parts.part_id_for_product(product_id)
    return (
        reverse("backoffice:part_detail", kwargs={"part_id": pid}) if pid else reverse("backoffice:dashboard")
    )


@require_POST
def product_publication(request: HttpRequest, product_id: UUID, action: str) -> HttpResponse:
    reason = request.POST.get("reason", "").strip()
    if action == "publier":
        require(request.user, "catalog.publish_product")
        run(request, catalog.publish_product, success="Produit publié sur le site.", product_id=product_id)
    elif action == "depublier":
        require(request.user, "catalog.publish_product")
        run(
            request,
            catalog.unpublish_product,
            success="Produit retiré du site.",
            product_id=product_id,
            reason=reason or "Dépublication manuelle",
        )
    elif action == "archiver":
        require(request.user, "catalog.archive_product")
        run(
            request,
            catalog.archive_product,
            success="Produit archivé.",
            product_id=product_id,
            reason=reason or "Archivage",
        )
    else:
        messages.error(request, "Action inconnue.")
    return _back(request, _detail_url(product_id))


@require_POST
def product_price(request: HttpRequest, product_id: UUID) -> HttpResponse:
    require(request.user, "catalog.manage_prices")
    form = f.PriceForm(request.POST)
    if form.is_valid():
        run(
            request,
            catalog.change_price,
            success="Prix mis à jour.",
            product_id=product_id,
            list_price=form.cleaned_data["list_price"],
        )
    else:
        messages.error(request, "Prix invalide.")
    return _back(request, _detail_url(product_id))


@require_POST
def product_image_add(request: HttpRequest, product_id: UUID) -> HttpResponse:
    require(request.user, EDIT)
    form = f.ImageUploadForm(request.POST, request.FILES)
    if form.is_valid():
        upload = form.cleaned_data["image"]
        if upload.size > 15 * 1024 * 1024:
            messages.error(request, "Photo trop lourde (15 Mo au plus).")
        else:
            run(
                request,
                catalog.add_image,
                success="Photo ajoutée. Les formats optimisés sont générés en arrière-plan.",
                product_id=product_id,
                data=upload.read(),
                alt_text=form.cleaned_data["alt_text"],
                original_name=upload.name,
            )
    else:
        messages.error(request, " ".join(e for errs in form.errors.values() for e in errs))
    return _back(request, _detail_url(product_id))


@require_POST
def product_image_action(request: HttpRequest, product_id: UUID, image_id: UUID, action: str) -> HttpResponse:
    require(request.user, EDIT)
    if action == "supprimer":
        run(request, catalog.remove_image, success="Photo supprimée.", image_id=image_id)
    elif action in ("monter", "descendre", "principale"):
        ids = [i.id for i in catalog.get_product(product_id).images]
        if image_id in ids:
            i = ids.index(image_id)
            ids.pop(i)
            ids.insert(
                0
                if action == "principale"
                else max(0, i - 1)
                if action == "monter"
                else min(len(ids), i + 1),
                image_id,
            )
            run(request, catalog.reorder_images, product_id=product_id, ordered_ids=ids)
    elif action == "texte":
        run(
            request,
            catalog.update_image,
            success="Texte alternatif enregistré.",
            image_id=image_id,
            alt_text=request.POST.get("alt_text", ""),
        )
    return _back(request, _detail_url(product_id))


# --- Pièces ----------------------------------------------------------------------------------


@require_GET
def part_list(request: HttpRequest) -> HttpResponse:
    require(request.user, VIEW)
    q, status, condition = (
        request.GET.get("q", "").strip(),
        request.GET.get("statut", ""),
        request.GET.get("etat", ""),
    )
    if wants_xlsx(request):
        return _parts_xlsx(request, parts.staff_list(q=q, status=status, condition=condition))
    page = paginate(request, parts.staff_list(q=q, status=status, condition=condition))
    rows = parts.staff_cards(page.object_list)
    stock = inventory.availability_for([c.product_id for c, _ in rows])
    context = {
        "page": page,
        "rows": [(card, p, stock.get(card.product_id)) for card, p in rows],
        "q": q,
        "status": status,
        "condition": condition,
        "statuses": catalog.choice_sets()["status"],
        "conditions": parts.choice_sets()["condition"],
        "base_query": query_without(request, "page"),
    }
    return render(request, "backoffice/catalogue/part_list.html", context)


def _parts_xlsx(request: HttpRequest, queryset) -> HttpResponse:
    """Liste filtrée des pièces avec prix et stock ; coût moyen seulement avec `catalog.view_costs`."""
    rows = parts.staff_cards(queryset[:EXPORT_LIMIT])
    ids = [c.product_id for c, _ in rows]
    stock, products = inventory.availability_for(ids), catalog.products_by_ids(ids, with_images=False)
    with_costs = request.user.has_perm("catalog.view_costs")
    header = ["reference_interne", "titre", "catégorie", "marque", "état", "grade", "références OEM"]
    header += ["publication", "prix", "prix remisé", "stock physique", "réservé", "disponible", "seuil"]
    header += ["coût moyen (PMP)"] if with_costs else []
    lines = []
    for card, _ in rows:
        p, a = products.get(card.product_id), stock.get(card.product_id)
        line = [card.sku, card.title, p.category_name if p else "", card.brand_name, card.condition_label]
        line += [card.grade, " | ".join(card.oem_refs), p.status_label if p else ""]
        line += [card.list_price, card.effective_price]
        line += [a.on_hand, a.allocated, a.available, a.minimum_quantity] if a else [0, 0, 0, 0]
        line += [a.average_cost if a else None] if with_costs else []
        lines.append(line)
    return spreadsheets.xlsx_response(export_filename("pieces"), [("Pièces", header, lines)])


@require_http_methods(["GET", "POST"])
def part_create(request: HttpRequest) -> HttpResponse:
    require(request.user, EDIT)
    form = f.PartForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        part, ok = run(
            request,
            parts.create_part,
            form=form,
            success="Pièce créée. Ajoutez les photos et les compatibilités.",
            title=d["title"],
            category_id=d["category_id"],
            description=d["description"],
            list_price=d["list_price"] or 0,
            data=form.data_dict(),
            unique_item=d["unique_item"],
            references=form.references(),
        )
        if ok:
            return redirect("backoffice:part_detail", part_id=part.pk)
    return render(
        request, "backoffice/catalogue/part_form.html", {"form": form}, status=422 if form.errors else 200
    )


@require_http_methods(["GET", "POST"])
def part_detail(request: HttpRequest, part_id: UUID) -> HttpResponse:
    require(request.user, VIEW)
    detail = parts.staff_detail(part_id)
    card, product = detail.card, detail.product
    initial = {
        "title": product.title,
        "category_id": str(product.category_id or ""),
        "description": product.description,
        "tax_category": product.tax_category,
        "slug": product.slug,
        "brand_id": str(detail.brand_id or ""),
        "condition": card.condition,
        "condition_grade": card.grade,
        "technical_description": detail.technical_description,
        "customs_code": detail.customs_code,
        "donor_vin": detail.donor_vin,
        "commercial_warranty_months": card.commercial_warranty_months,
        "commercial_warranty_terms": detail.commercial_warranty_terms,
    }
    form = f.PartForm(request.POST or None, initial=initial)
    form.fields.pop("unique_item")
    form.fields.pop("oem_refs")
    form.fields.pop("manufacturer_refs")
    if request.method == "POST":
        require(request.user, EDIT)
        if form.is_valid():
            d = form.cleaned_data
            _, ok = run(
                request,
                parts.update_part,
                form=form,
                success="Fiche enregistrée.",
                part_id=part_id,
                expected_version=int(request.POST.get("version", 0)),
                product_version=int(request.POST.get("product_version", 0)),
                title=d["title"],
                category_id=d["category_id"],
                description=d["description"],
                tax_category=d["tax_category"],
                slug=d["slug"] or product.slug,
                data=form.data_dict(),
            )
            if ok:
                return redirect("backoffice:part_detail", part_id=part_id)
    context = {
        "detail": detail,
        "card": card,
        "product": product,
        "form": form,
        "price_form": f.PriceForm(initial={"list_price": product.list_price}),
        "image_form": f.ImageUploadForm(),
        "reference_form": f.ReferenceForm(),
        "fitment_form": f.FitmentForm(),
        "stock": inventory.availability_for([product.id]).get(product.id),
        "publication_problems": catalog.publication_problems(product.id)
        if product.status != "PUBLISHED"
        else [],
        "can_fitments": request.user.has_perm("parts.manage_fitments"),
    }
    return render(
        request, "backoffice/catalogue/part_detail.html", context, status=422 if form.errors else 200
    )


@require_POST
def part_reference(request: HttpRequest, part_id: UUID, reference_id: UUID | None = None) -> HttpResponse:
    require(request.user, EDIT)
    if reference_id:
        run(request, parts.remove_reference, success="Référence supprimée.", reference_id=reference_id)
    else:
        form = f.ReferenceForm(request.POST)
        if form.is_valid():
            run(
                request,
                parts.add_reference,
                success="Référence ajoutée.",
                part_id=part_id,
                **form.cleaned_data,
            )
        else:
            messages.error(request, "Référence invalide.")
    return redirect("backoffice:part_detail", part_id=part_id)


@require_POST
def part_fitment(request: HttpRequest, part_id: UUID, fitment_id: UUID | None = None) -> HttpResponse:
    require(request.user, "parts.manage_fitments")
    if fitment_id:
        run(request, parts.remove_fitment, success="Compatibilité supprimée.", fitment_id=fitment_id)
    else:
        form = f.FitmentForm(request.POST)
        if form.is_valid():
            d = form.cleaned_data
            run(
                request,
                parts.save_fitment,
                success="Compatibilité enregistrée.",
                part_id=part_id,
                configuration_id=UUID(d["configuration_id"]),
                status=d["status"],
                source=d["source"],
                notes=d["notes"],
            )
        else:
            messages.error(request, "Choisissez une configuration et un statut.")
    return _back(request, f"/gestion/pieces/{part_id}/")


@require_GET
def fitments(request: HttpRequest) -> HttpResponse:
    require(request.user, VIEW)
    status = request.GET.get("statut", "UNVERIFIED")
    status = status if status in dict(parts.choice_sets()["fitment"]) or status == "" else "UNVERIFIED"
    return render(
        request,
        "backoffice/catalogue/fitments.html",
        {
            "rows": parts.fitments_list(status=status),
            "status": status,
            "statuses": parts.choice_sets()["fitment"],
            "can_edit": request.user.has_perm("parts.manage_fitments"),
        },
    )


# --- Catégories, marques, promotions ---------------------------------------------------------


@require_http_methods(["GET", "POST"])
def catalogue_settings(request: HttpRequest) -> HttpResponse:
    require(request.user, VIEW)
    category_form, brand_form = f.CategoryForm(prefix="cat"), f.BrandForm(prefix="brand")
    if request.method == "POST":
        require(request.user, EDIT)
        if "cat-name" in request.POST:
            category_form = f.CategoryForm(request.POST, prefix="cat")
            if category_form.is_valid():
                d = category_form.cleaned_data
                _, ok = run(
                    request,
                    catalog.save_category,
                    form=category_form,
                    success="Catégorie enregistrée.",
                    name=d["name"],
                    kind=d["kind"],
                    parent_id=d["parent_id"] or None,
                    position=d["position"] or 0,
                )
                if ok:
                    return redirect("backoffice:catalogue")
        else:
            brand_form = f.BrandForm(request.POST, prefix="brand")
            if brand_form.is_valid():
                d = brand_form.cleaned_data
                _, ok = run(
                    request,
                    catalog.save_brand,
                    form=brand_form,
                    success="Marque enregistrée.",
                    name=d["name"],
                    oem_make_id=d["oem_make_id"] or None,
                )
                if ok:
                    return redirect("backoffice:catalogue")
    context = {
        "categories": catalog.categories(),
        "brands": catalog.brands(),
        "promotions": catalog.promotions(),
        "category_form": category_form,
        "brand_form": brand_form,
        "can_prices": request.user.has_perm("catalog.manage_prices"),
    }
    return render(request, "backoffice/catalogue/settings.html", context)


@require_http_methods(["GET", "POST"])
def promotion_edit(request: HttpRequest, promotion_id: UUID | None = None) -> HttpResponse:
    require(request.user, "catalog.manage_prices")
    current = next((p for p in catalog.promotions() if p.id == promotion_id), None) if promotion_id else None
    initial = {}
    if current:
        skus = [p.sku for p in catalog.products_by_ids(current.product_ids, with_images=False).values()]
        initial = {
            "name": current.name,
            "kind": current.kind,
            "value": current.value,
            "starts_at": current.starts_at,
            "ends_at": current.ends_at,
            "is_active": current.is_active,
            "product_skus": ", ".join(skus),
            "category_ids": [str(c) for c in current.category_ids],
            "version": current.version,
        }
    form = f.PromotionForm(request.POST or None, initial=initial)
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        _, ok = run(
            request,
            catalog.save_promotion,
            form=form,
            success="Promotion enregistrée.",
            promotion_id=promotion_id,
            name=d["name"],
            kind=d["kind"],
            value=d["value"],
            starts_at=d["starts_at"],
            ends_at=d["ends_at"],
            is_active=d["is_active"],
            product_ids=d["product_skus"],
            category_ids=[UUID(c) for c in d["category_ids"]],
        )
        if ok:
            return redirect("backoffice:catalogue")
    return render(
        request,
        "backoffice/catalogue/promotion_form.html",
        {"form": form, "promotion": current},
        status=422 if form.errors else 200,
    )


# --- Référentiel -----------------------------------------------------------------------------

REFERENCE_FORMS = {
    "make": f.MakeForm,
    "model": f.ModelForm,
    "configuration": f.ConfigurationForm,
    "feature": f.FeatureForm,
}


@require_http_methods(["GET", "POST"])
def reference_data(request: HttpRequest) -> HttpResponse:
    require(request.user, VIEW)
    forms = {key: cls(prefix=key) for key, cls in REFERENCE_FORMS.items()}
    if request.method == "POST":
        require(request.user, "autodata.manage_reference")
        key = request.POST.get("form")
        if key in REFERENCE_FORMS:
            form = forms[key] = REFERENCE_FORMS[key](request.POST, prefix=key)
            if form.is_valid():
                d = form.cleaned_data
                calls = {
                    "make": lambda: run(
                        request,
                        autodata.save_make,
                        form=form,
                        success="Constructeur enregistré.",
                        name=d["name"],
                    ),
                    "model": lambda: run(
                        request,
                        autodata.save_model,
                        form=form,
                        success="Modèle enregistré.",
                        make_id=UUID(d["make_id"]),
                        name=d["name"],
                    ),
                    "configuration": lambda: run(
                        request,
                        autodata.save_configuration,
                        form=form,
                        success="Configuration enregistrée.",
                        model_id=UUID(d["model_id"]),
                        data=form.data_dict(),
                    ),
                    "feature": lambda: run(
                        request,
                        autodata.save_feature,
                        form=form,
                        success="Équipement enregistré.",
                        family=d["family"],
                        name=d["name"],
                    ),
                }
                _, ok = calls[key]()
                if ok:
                    return redirect(f"{request.path}#{key}")
    context = {
        "forms": forms,
        "makes": autodata.makes(),
        "models": autodata.all_models(),
        "configurations": autodata.all_configurations(),
        "features": autodata.features(),
        "can_edit": request.user.has_perm("autodata.manage_reference"),
    }
    return render(request, "backoffice/catalogue/reference.html", context)
