"""Catalogue public : véhicules, pièces, promotions, recherche, demande (SPEC §10.1)."""

from __future__ import annotations

import json

from django.contrib import messages
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.http import require_GET, require_http_methods

from apps.autodata import api as autodata
from apps.catalog import api as catalog
from apps.content import api as content
from apps.core import ratelimit
from apps.core.usecase import UseCaseContext, client_ip
from apps.crm import api as crm
from apps.inventory import api as inventory
from apps.parts import api as parts
from apps.storefront import catalogue as cat
from apps.storefront.forms import CONSENT_TEXT, InquiryForm
from apps.vehicles import api as vehicles

INQUIRY_LIMIT = 5
INQUIRY_WINDOW = 10 * 60


def _page_number(request: HttpRequest) -> int:
    try:
        return max(1, int(request.GET.get("page", 1)))
    except ValueError:
        return 1


def _query_without(request: HttpRequest, *keys: str) -> str:
    params = request.GET.copy()
    for key in keys:
        params.pop(key, None)
    return params.urlencode()


def _home_brand(slug: str):
    """Marque de l'accueil absente du référentiel (aucun véhicule saisi) : nom affiché quand même."""
    from types import SimpleNamespace

    from django.utils.text import slugify

    from apps.storefront.web.public import HOME_BRANDS

    names = {slugify(b["name"]): b["name"] for b in HOME_BRANDS}
    return SimpleNamespace(slug=slug, name=names[slug]) if slug in names else None


@require_GET
def vehicle_list(request: HttpRequest) -> HttpResponse:
    filters = cat.vehicle_filters(request.GET)
    page, cards = vehicles.search(filters, _page_number(request))
    facets = vehicles.facets()
    make = (autodata.make_by_slug(filters.make) or _home_brand(filters.make)) if filters.make else None
    if make and all(m["slug"] != make.slug for m in facets["makes"]):
        # Marque connue sans véhicule en ligne (lien depuis l'accueil) : elle reste affichée et choisie.
        facets = {**facets, "makes": [*facets["makes"], {"slug": make.slug, "name": make.name}]}
    context = {
        "make": make,
        "filters": filters,
        "page": page,
        "tiles": cat.vehicle_tiles(cards),
        "facets": facets,
        "choices": vehicles.choices(),
        "features": autodata.features(),
        "sorts": vehicles.SORTS,
        "base_query": _query_without(request, "page"),
        "banners": content.live_banners("VEHICLES"),
    }
    template = "storefront/vehicles.html#results" if request.htmx else "storefront/vehicles.html"
    return render(request, template, context)


def _public_product(slug: str, kind: str, route: str):
    product, new_slug = catalog.product_by_slug(slug)
    if new_slug:
        return None, redirect(route, slug=new_slug, permanent=True)  # CAT-06
    if product is None or product.kind != kind or not product.is_public:
        raise Http404
    return product, None


@require_GET
def vehicle_detail(request: HttpRequest, slug: str) -> HttpResponse:
    product, moved = _public_product(slug, "VEHICLE", "storefront:vehicle_detail")
    if moved:
        return moved
    detail = vehicles.detail_by_product(product.id)
    status = cat.vehicle_statuses([product.id])[product.id]
    if detail is None or status.code == "HIDDEN":
        raise Http404
    context = {
        "product": product,
        "detail": detail,
        "card": detail.card,
        "status": status,
        "similar": cat.vehicle_tiles(vehicles.similar(product.id)),
        "jsonld": _vehicle_jsonld(request, product, detail, status),
        "is_favorite": _is_favorite(request, product.id),
    }
    return render(request, "storefront/vehicle_detail.html", context)


_JSON_SCRIPT_ESCAPES = {ord("<"): "\\u003C", ord(">"): "\\u003E", ord("&"): "\\u0026"}


def _jsonld(data: dict) -> str:
    """JSON-LD sûr dans une balise <script> : <, > et & échappés, comme `json_script` de Django."""
    return json.dumps(data, ensure_ascii=False).translate(_JSON_SCRIPT_ESCAPES)


def _vehicle_jsonld(request, product, detail, status) -> str:
    card = detail.card
    data = {
        "@context": "https://schema.org",
        "@type": "Vehicle",
        "name": product.title,
        "brand": {"@type": "Brand", "name": card.make_name},
        "model": card.model_name,
        "vehicleModelDate": str(card.year) if card.year else None,
        "mileageFromOdometer": {"@type": "QuantitativeValue", "value": card.mileage_km, "unitCode": "KMT"}
        if card.mileage_km is not None
        else None,
        "fuelType": card.fuel_label or None,
        "vehicleTransmission": card.gearbox_label or None,
        "bodyType": card.body_label or None,
        "color": detail.exterior_color or None,
        "itemCondition": "https://schema.org/NewCondition"
        if card.condition == "NEW"
        else "https://schema.org/UsedCondition",
        "image": [request.build_absolute_uri(i.url) for i in product.images[:5]],
        "url": request.build_absolute_uri(),
        "offers": {
            "@type": "Offer",
            "price": f"{card.effective_price:.2f}",
            "priceCurrency": "EUR",
            "availability": "https://schema.org/InStock"
            if status.code == "AVAILABLE"
            else "https://schema.org/SoldOut"
            if status.code == "SOLD"
            else "https://schema.org/LimitedAvailability",
        },
    }
    return _jsonld({k: v for k, v in data.items() if v is not None})


@require_GET
def part_list(request: HttpRequest) -> HttpResponse:
    if request.GET.get("vehicule") or ("vehicule" in request.GET and "etape" not in request.GET):
        cat.remember_configuration(request.session, request.GET.get("vehicule"))
        query = _query_without(request, "vehicule", "make", "model", "year")
        return redirect(f"{reverse('storefront:parts')}?{query}" if query else reverse("storefront:parts"))
    configuration = cat.selected_configuration(request.session)
    filters = cat.part_filters(request.GET, configuration.id if configuration else None)
    page, cards = parts.search(filters, _page_number(request))
    context = {
        "filters": filters,
        "page": page,
        "tiles": cat.part_tiles(cards, configuration.id if configuration else None),
        "configuration": configuration,
        "categories": list(catalog.categories("PART")),
        "brands": catalog.brands(),
        "conditions": parts.conditions(),
        "sorts": parts.SORTS,
        "base_query": _query_without(request, "page", "make", "model", "year", "etape", "vehicule"),
        "banners": content.live_banners("PARTS"),
        **_selector_context(request),
    }
    template = "storefront/parts.html#results" if request.htmx else "storefront/parts.html"
    return render(request, template, context)


def _selector_context(request: HttpRequest) -> dict:
    make_id = cat._uuid(request.GET.get("make"))
    models = autodata.models_for(make_id) if make_id else []
    model_id = cat._uuid(request.GET.get("model"))
    model_id = model_id if any(m.id == model_id for m in models) else None
    years = autodata.years_for_model(model_id) if model_id else []
    year = cat._int(request.GET.get("year"), low=1950, high=2100)
    year = year if year in years else None
    return {
        "makes": autodata.makes(),
        "make_id": make_id,
        "models": models,
        "model_id": model_id,
        "years": years,
        "year": year,
        "configurations": autodata.configurations_for(model_id, year) if model_id and year else [],
    }


@require_GET
def vehicle_selector(request: HttpRequest) -> HttpResponse:
    """Sélecteur de véhicule en cascade : constructeur, modèle, année, configuration (PRT-07)."""
    return render(request, "storefront/_vehicle_selector.html", _selector_context(request))


@require_GET
def _is_favorite(request: HttpRequest, product_id) -> bool:
    return request.user.is_authenticated and catalog.is_favorite(request.user.pk, product_id)


def _available(product_id) -> int:
    a = inventory.availability_for([product_id]).get(product_id)
    return max(a.available, 0) if a else 0


def part_detail(request: HttpRequest, slug: str) -> HttpResponse:
    product, moved = _public_product(slug, "PART", "storefront:part_detail")
    if moved:
        return moved
    detail = parts.detail_by_product(product.id)
    if detail is None:
        raise Http404
    configuration = cat.selected_configuration(request.session)
    status = cat.part_statuses([product.id])[product.id]
    fitment = next(
        (f for f in detail.fitments if configuration and f.configuration.id == configuration.id), None
    )
    data = {
        "@context": "https://schema.org",
        "@type": "Product",
        "name": product.title,
        "sku": product.sku,
        "brand": {"@type": "Brand", "name": detail.card.brand_name} if detail.card.brand_name else None,
        "mpn": next((r.value for r in detail.references if r.kind == "MANUFACTURER"), None),
        "image": [request.build_absolute_uri(i.url) for i in product.images[:5]],
        "itemCondition": "https://schema.org/NewCondition"
        if detail.card.condition == "NEW"
        else "https://schema.org/UsedCondition",
        "offers": {
            "@type": "Offer",
            "price": f"{detail.card.effective_price:.2f}",
            "priceCurrency": "EUR",
            "availability": "https://schema.org/InStock"
            if status.code == "AVAILABLE"
            else "https://schema.org/OutOfStock",
        },
    }
    context = {
        "product": product,
        "detail": detail,
        "card": detail.card,
        "status": status,
        "configuration": configuration,
        "fitment": fitment,
        "similar": cat.part_tiles(parts.similar(product.id), configuration.id if configuration else None),
        "jsonld": _jsonld({k: v for k, v in data.items() if v is not None}),
        "is_favorite": _is_favorite(request, product.id),
        "available": _available(product.id),
    }
    return render(request, "storefront/part_detail.html", context)


@require_GET
def promotions(request: HttpRequest) -> HttpResponse:
    vehicle_tiles, part_tiles = cat.promoted()
    return render(
        request, "storefront/promotions.html", {"vehicle_tiles": vehicle_tiles, "part_tiles": part_tiles}
    )


@require_GET
def search(request: HttpRequest) -> HttpResponse:
    results = cat.global_search(request.GET.get("q", ""))
    return render(request, "storefront/search.html", {"results": results})


@require_http_methods(["GET", "POST"])
def inquiry(request: HttpRequest) -> HttpResponse:
    """Demande sur un produit : `?produit=<sku>&type=<kind>` (SPEC §10.1)."""
    sku = request.GET.get("produit", "")[:40]
    product_id = catalog.product_id_by_sku(sku) if sku else None
    product = catalog.get_product(product_id) if product_id else None
    allow_reservation = bool(
        product
        and product.kind == "VEHICLE"
        and cat.vehicle_statuses([product.id])[product.id].code == "AVAILABLE"
    )
    requested = request.GET.get("type", "").upper()
    initial = {"kind": requested if requested in dict(InquiryForm.KINDS) else "INFORMATION"}
    form = InquiryForm(
        request.POST or None,
        initial=initial,
        allow_reservation=allow_reservation,
        remote_ip=client_ip(request),
    )
    status, code = None, 200
    if request.method == "POST":
        if not ratelimit.hit(
            f"inquiry:{client_ip(request)}", limit=INQUIRY_LIMIT, window_seconds=INQUIRY_WINDOW
        ):
            status, code = "limited", 429
        elif form.is_valid():
            if not form.is_spam():
                data = form.cleaned_data
                kind_label = dict(InquiryForm.KINDS)[data["kind"]]
                crm.submit_inquiry(
                    UseCaseContext.from_request(request),
                    kind=data["kind"],
                    channel=crm.InquiryChannel.WEB,
                    first_name=data["first_name"],
                    last_name=data["last_name"],
                    email=data["email"],
                    phone=data["phone"],
                    subject=f"{kind_label} : {product.title} ({product.sku})"[:120]
                    if product
                    else kind_label,
                    message=data["message"] or kind_label,
                    consent_text=CONSENT_TEXT,
                    product_id=product.id if product else None,
                )
            status = "sent"
            if not request.htmx:
                messages.success(
                    request, "Merci, votre demande a bien été transmise. Nous vous recontactons rapidement."
                )
                return redirect(request.get_full_path())
        else:
            code = 422
    template = "storefront/inquiry.html#inquiry-form" if request.htmx else "storefront/inquiry.html"
    return render(request, template, {"form": form, "status": status, "product": product}, status=code)
