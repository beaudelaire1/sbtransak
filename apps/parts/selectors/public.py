"""Catalogue public des pièces (PUB-03, PUB-04, PUB-05, PRT-07)."""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from uuid import UUID

from django.core.paginator import Paginator
from django.db.models import F, QuerySet

from apps.catalog import api as catalog
from apps.parts.domain.references import normalize_reference
from apps.parts.models import Fitment, Part

PER_PAGE = 24
SORTS = {
    "pertinence": ("-product__published_at",),
    "prix-croissant": ("effective_price", "-product__published_at"),
    "prix-decroissant": ("-effective_price", "-product__published_at"),
    "nouveautes": ("-product__published_at",),
}


@dataclass
class PartFilters:
    category: str = ""
    brand: str = ""
    oem: str = ""
    manufacturer_ref: str = ""
    price_min: Decimal | None = None
    price_max: Decimal | None = None
    condition: list[str] = field(default_factory=list)
    configuration_id: UUID | None = None
    promotion: bool = False
    sort: str = "pertinence"
    ids: list | None = None  # restriction calculée ailleurs (disponibilité, recherche)


def public_queryset() -> QuerySet:
    qs = Part.objects.filter(product__status="PUBLISHED")
    return qs.annotate(
        discount=catalog.discount_subquery(
            product_ref="product_id", price_ref="product__list_price", path_ref="product__category__path"
        ),
        effective_price=F("product__list_price") - F("discount"),
    )


def apply_filters(qs: QuerySet, f: PartFilters) -> QuerySet:
    if f.ids is not None:
        qs = qs.filter(product_id__in=f.ids)
    if f.category:
        cat = catalog.category_by_slug("PART", f.category)
        qs = qs.filter(product__category_id__in=catalog.category_ids_under(cat.id)) if cat else qs.none()
    if f.brand:
        qs = qs.filter(brand__slug=f.brand)
    if f.oem:
        qs = qs.filter(references__kind="OEM", references__normalized__startswith=normalize_reference(f.oem))
    if f.manufacturer_ref:
        qs = qs.filter(
            references__kind="MANUFACTURER",
            references__normalized__startswith=normalize_reference(f.manufacturer_ref),
        )
    if f.price_min is not None:
        qs = qs.filter(effective_price__gte=f.price_min)
    if f.price_max is not None:
        qs = qs.filter(effective_price__lte=f.price_max)
    if f.condition:
        qs = qs.filter(condition__in=f.condition)
    if f.configuration_id:
        qs = qs.filter(fitments__configuration_id=f.configuration_id)
    if f.promotion:
        qs = qs.filter(discount__gt=0)
    return qs.distinct() if (f.oem or f.manufacturer_ref or f.configuration_id) else qs


def search(f: PartFilters, page: int = 1):
    qs = apply_filters(public_queryset(), f).select_related("product", "brand")
    qs = qs.order_by(*SORTS.get(f.sort, SORTS["pertinence"]))
    return Paginator(qs, PER_PAGE).get_page(page)


def product_ids_by_reference(query: str) -> list[UUID]:
    """Recherche par référence normalisée : exacte puis partielle (trigrammes)."""
    from django.contrib.postgres.search import TrigramSimilarity

    norm = normalize_reference(query)
    if len(norm) < 3:
        return []
    exact = list(Part.objects.filter(references__normalized=norm).values_list("product_id", flat=True))
    if exact:
        return list(dict.fromkeys(exact))
    partial = Part.objects.filter(references__normalized__contains=norm).values_list("product_id", flat=True)[
        :100
    ]
    found = list(dict.fromkeys(partial))
    if found:
        return found
    from apps.parts.models import PartReference

    similar = (
        PartReference.objects.annotate(sim=TrigramSimilarity("normalized", norm))
        .filter(sim__gte=0.5)
        .order_by("-sim")
        .values_list("part__product_id", flat=True)[:50]
    )
    return list(dict.fromkeys(similar))


def fitment_status_for(product_ids, configuration_id) -> dict[UUID, str]:
    rows = Fitment.objects.filter(part__product_id__in=list(product_ids), configuration_id=configuration_id)
    return dict(rows.values_list("part__product_id", "status"))
