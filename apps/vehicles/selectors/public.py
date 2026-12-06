"""Catalogue public des véhicules : filtres combinables exécutés en base (PUB-02, PUB-04, PUB-05)."""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal

from django.core.paginator import Paginator
from django.db.models import F, Q, QuerySet

from apps.catalog import api as catalog
from apps.vehicles.domain.states import Lifecycle
from apps.vehicles.models import Vehicle

PER_PAGE = 24
SORTS = {
    "pertinence": ("-product__published_at",),
    "prix-croissant": ("effective_price", "-product__published_at"),
    "prix-decroissant": ("-effective_price", "-product__published_at"),
    "annee": ("-year", "-product__published_at"),
    "kilometrage": ("mileage_km", "-product__published_at"),
    "nouveautes": ("-product__published_at",),
}


@dataclass
class VehicleFilters:
    make: str = ""
    model: str = ""
    price_min: Decimal | None = None
    price_max: Decimal | None = None
    year_min: int | None = None
    year_max: int | None = None
    km_max: int | None = None
    fuel: list[str] = field(default_factory=list)
    gearbox: list[str] = field(default_factory=list)
    transmission: list[str] = field(default_factory=list)
    body: list[str] = field(default_factory=list)
    color: str = ""
    condition: str = ""
    power_min: int | None = None
    doors: int | None = None
    seats: int | None = None
    warranty: bool = False
    features: list[str] = field(default_factory=list)
    category: str = ""
    sort: str = "pertinence"
    ids: list | None = None


def public_queryset() -> QuerySet:
    """Véhicules visibles : produit publié, cycle différent de « retiré »."""
    qs = Vehicle.objects.filter(product__status="PUBLISHED").exclude(status=Lifecycle.WITHDRAWN)
    return qs.annotate(
        discount=catalog.discount_subquery(
            product_ref="product_id", price_ref="product__list_price", path_ref="product__category__path"
        ),
        effective_price=F("product__list_price") - F("discount"),
    )


def apply_filters(qs: QuerySet, f: VehicleFilters) -> QuerySet:
    if f.ids is not None:
        qs = qs.filter(product_id__in=f.ids)
    if f.make:
        qs = qs.filter(model__make__slug=f.make)
    if f.model:
        qs = qs.filter(model__slug=f.model)
    if f.category:
        cat = catalog.category_by_slug("VEHICLE", f.category)
        qs = qs.filter(product__category_id__in=catalog.category_ids_under(cat.id)) if cat else qs.none()
    if f.price_min is not None:
        qs = qs.filter(effective_price__gte=f.price_min)
    if f.price_max is not None:
        qs = qs.filter(effective_price__lte=f.price_max)
    if f.year_min:
        qs = qs.filter(year__gte=f.year_min)
    if f.year_max:
        qs = qs.filter(year__lte=f.year_max)
    if f.km_max is not None:
        qs = qs.filter(mileage_km__lte=f.km_max)
    for name, values in (
        ("fuel_type", f.fuel),
        ("gearbox", f.gearbox),
        ("transmission", f.transmission),
        ("body_type", f.body),
    ):
        if values:
            qs = qs.filter(**{f"{name}__in": values})
    if f.color:
        qs = qs.filter(exterior_color__iexact=f.color)
    if f.condition:
        qs = qs.filter(condition=f.condition)
    if f.power_min:
        qs = qs.filter(power_hp__gte=f.power_min)
    if f.doors:
        qs = qs.filter(doors=f.doors)
    if f.seats:
        qs = qs.filter(seats=f.seats)
    if f.warranty:
        qs = qs.filter(commercial_warranty_months__gt=0)
    for slug in f.features:  # tous les équipements demandés
        qs = qs.filter(features__slug=slug)
    return qs.distinct() if f.features else qs


def search(f: VehicleFilters, page: int = 1):
    qs = apply_filters(public_queryset(), f).select_related("product", "model__make")
    qs = qs.order_by(*SORTS.get(f.sort, SORTS["pertinence"]))
    return Paginator(qs, PER_PAGE).get_page(page)


def facets() -> dict:
    """Valeurs proposées dans les filtres, calculées sur les véhicules visibles."""
    qs = public_queryset()
    makes = qs.values("model__make__slug", "model__make__name").distinct().order_by("model__make__name")
    models = qs.values("model__slug", "model__name", "model__make__slug").distinct().order_by("model__name")
    colors = (
        qs.exclude(exterior_color="")
        .values_list("exterior_color", flat=True)
        .distinct()
        .order_by("exterior_color")
    )
    years = qs.exclude(year=None).values_list("year", flat=True).distinct().order_by("-year")
    return {
        "makes": [{"slug": m["model__make__slug"], "name": m["model__make__name"]} for m in makes],
        "models": [
            {"slug": m["model__slug"], "name": m["model__name"], "make": m["model__make__slug"]}
            for m in models
        ],
        "colors": list(dict.fromkeys(c.capitalize() for c in colors)),
        "years": list(years),
        "fuels": sorted(set(qs.exclude(fuel_type="").values_list("fuel_type", flat=True))),
        "bodies": sorted(set(qs.exclude(body_type="").values_list("body_type", flat=True))),
    }


def similar(vehicle: Vehicle, limit: int = 4) -> list[Vehicle]:
    """VEH-08 : même modèle, puis même carrosserie dans ±20 % du prix."""
    base = public_queryset().exclude(pk=vehicle.pk).select_related("product", "model__make")
    same_model = list(base.filter(model_id=vehicle.model_id).order_by("-product__published_at")[:limit])
    if len(same_model) >= limit or not vehicle.body_type:
        return same_model
    price = vehicle.product.list_price
    others = (
        base.exclude(pk__in=[v.pk for v in same_model])
        .filter(
            Q(body_type=vehicle.body_type),
            effective_price__gte=price * Decimal("0.8"),
            effective_price__lte=price * Decimal("1.2"),
        )
        .order_by("-product__published_at")[: limit - len(same_model)]
    )
    return same_model + list(others)
