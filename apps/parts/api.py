"""Façade publique du module `parts`."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from uuid import UUID

from apps.autodata import api as autodata
from apps.catalog import api as catalog
from apps.parts.domain.references import normalize_reference
from apps.parts.models import Fitment, Part
from apps.parts.selectors import public as _public
from apps.parts.selectors.public import PER_PAGE, SORTS, PartFilters
from apps.parts.services.parts import (
    add_reference,
    create_part,
    remove_fitment,
    remove_reference,
    save_fitment,
    update_part,
)

FITMENT_LABELS = dict(Fitment.Status.choices)


@dataclass(frozen=True, slots=True)
class PartCard:
    id: UUID
    product_id: UUID
    slug: str
    sku: str
    title: str
    brand_name: str
    condition: str
    condition_label: str
    grade: str
    tracking: str
    list_price: Decimal
    discount: Decimal
    effective_price: Decimal
    image: catalog.ImageView | None
    commercial_warranty_months: int | None
    oem_refs: tuple[str, ...] = ()

    @property
    def is_discounted(self) -> bool:
        return self.discount > 0


@dataclass(frozen=True, slots=True)
class ReferenceView:
    id: UUID
    kind: str
    kind_label: str
    value: str


@dataclass(frozen=True, slots=True)
class FitmentView:
    id: UUID
    configuration: autodata.ConfigurationView
    status: str
    status_label: str
    source: str
    verified_at: datetime | None
    notes: str


@dataclass(frozen=True, slots=True)
class PartDetail:
    card: PartCard
    product: catalog.ProductView
    brand_id: UUID | None
    technical_description: str
    customs_code: str
    donor_vin: str
    commercial_warranty_terms: str
    references: tuple[ReferenceView, ...]
    fitments: tuple[FitmentView, ...]
    version: int


def _card(p: Part, image=None, discount: Decimal | None = None) -> PartCard:
    prod = p.product
    discount = getattr(p, "discount", discount if discount is not None else Decimal("0"))
    return PartCard(
        id=p.pk,
        product_id=p.product_id,
        slug=prod.slug,
        sku=prod.sku,
        title=prod.title,
        brand_name=p.brand.name if p.brand_id else "",
        condition=p.condition,
        condition_label=p.get_condition_display(),
        grade=p.condition_grade,
        tracking=p.tracking,
        list_price=prod.list_price,
        discount=discount,
        effective_price=prod.list_price - discount,
        image=image,
        commercial_warranty_months=p.commercial_warranty_months,
        oem_refs=tuple(r.value for r in p.references.all() if r.kind == "OEM")[:3],
    )


def search(filters: PartFilters, page: int = 1):
    page_obj = _public.search(filters, page)
    items = list(page_obj.object_list)
    from django.db.models import prefetch_related_objects

    prefetch_related_objects(items, "references")
    images = catalog.main_images([p.product_id for p in items])
    return page_obj, [_card(p, images.get(p.product_id)) for p in items]


def _qs():
    return Part.objects.select_related("product", "brand").prefetch_related("references")


def detail_by_product(product_id: UUID) -> PartDetail | None:
    p = _qs().filter(product_id=product_id).first()
    return _detail(p) if p else None


def _detail(p: Part) -> PartDetail:
    product = catalog.get_product(p.product_id)
    fitments = list(p.fitments.all())
    confs = autodata.configurations_by_ids([f.configuration_id for f in fitments])
    return PartDetail(
        card=_card(p, product.main_image, discount=product.price.discount),
        product=product,
        brand_id=p.brand_id,
        technical_description=p.technical_description,
        customs_code=p.customs_code,
        donor_vin=p.donor_vin,
        commercial_warranty_terms=p.commercial_warranty_terms,
        references=tuple(
            ReferenceView(id=r.pk, kind=r.kind, kind_label=r.get_kind_display(), value=r.value)
            for r in p.references.all()
        ),
        fitments=tuple(
            sorted(
                (
                    FitmentView(
                        id=f.pk,
                        configuration=confs[f.configuration_id],
                        status=f.status,
                        status_label=f.get_status_display(),
                        source=f.source,
                        verified_at=f.verified_at,
                        notes=f.notes,
                    )
                    for f in fitments
                ),
                key=lambda fv: (
                    fv.configuration.make_name,
                    fv.configuration.model_name,
                    fv.configuration.year_from,
                ),
            )
        ),
        version=p.version,
    )


def staff_detail(part_id: UUID) -> PartDetail:
    return _detail(_qs().get(pk=part_id))


def part_id_for_product(product_id: UUID) -> UUID | None:
    return Part.objects.filter(product_id=product_id).values_list("pk", flat=True).first()


def tracking_of(product_ids) -> dict[UUID, str]:
    return dict(Part.objects.filter(product_id__in=list(product_ids)).values_list("product_id", "tracking"))


def staff_list(*, q: str = "", status: str = "", condition: str = ""):
    from django.db.models import Q

    qs = _qs().order_by("-created_at")
    if status:
        qs = qs.filter(product__status=status)
    if condition:
        qs = qs.filter(condition=condition)
    if q:
        norm = normalize_reference(q)
        cond = Q(product__title__icontains=q) | Q(product__sku__iexact=q.strip())
        if len(norm) >= 3:
            cond |= Q(references__normalized__contains=norm)
        qs = qs.filter(cond).distinct()
    return qs


def staff_cards(qs) -> list[tuple[PartCard, Part]]:
    items = list(qs)
    images = catalog.main_images([p.product_id for p in items])
    return [(_card(p, images.get(p.product_id)), p) for p in items]


def cards_for_products(product_ids) -> dict[UUID, PartCard]:
    items = list(
        _public.public_queryset()
        .select_related("product", "brand")
        .prefetch_related("references")
        .filter(product_id__in=list(product_ids))
    )
    images = catalog.main_images([p.product_id for p in items])
    return {p.product_id: _card(p, images.get(p.product_id)) for p in items}


def product_ids_by_reference(query: str) -> list[UUID]:
    return _public.product_ids_by_reference(query)


def fitment_status_for(product_ids, configuration_id) -> dict[UUID, str]:
    return _public.fitment_status_for(product_ids, configuration_id)


def similar(product_id: UUID, limit: int = 4) -> list[PartCard]:
    """Même catégorie, de préférence compatibles avec les mêmes configurations."""
    p = Part.objects.select_related("product").filter(product_id=product_id).first()
    if p is None or not p.product.category_id:
        return []
    confs = list(p.fitments.values_list("configuration_id", flat=True))
    base = _public.public_queryset().exclude(pk=p.pk).filter(product__category_id=p.product.category_id)
    ranked = (
        list(
            base.filter(fitments__configuration_id__in=confs)
            .distinct()
            .select_related("product", "brand")[:limit]
        )
        if confs
        else []
    )
    if len(ranked) < limit:
        ranked += list(
            base.exclude(pk__in=[r.pk for r in ranked])
            .select_related("product", "brand")
            .order_by("-product__published_at")[: limit - len(ranked)]
        )
    images = catalog.main_images([r.product_id for r in ranked])
    return [_card(r, images.get(r.product_id)) for r in ranked]


@dataclass(frozen=True, slots=True)
class FitmentRow:
    id: UUID
    part_id: UUID
    part_title: str
    sku: str
    configuration_label: str
    status: str
    status_label: str
    source: str
    verified_at: datetime | None
    configuration_id: UUID | None = None


def fitments_list(*, status: str = "", limit: int = 300) -> list[FitmentRow]:
    """Compatibilités à vérifier ou vérifiées (gestion, /gestion/compatibilites/)."""
    qs = Fitment.objects.select_related("part__product").order_by("status", "-updated_at")
    if status:
        qs = qs.filter(status=status)
    rows = list(qs[:limit])
    confs = autodata.configurations_by_ids([f.configuration_id for f in rows])
    return [
        FitmentRow(
            f.pk,
            f.part_id,
            f.part.product.title,
            f.part.product.sku,
            confs[f.configuration_id].full_label,
            f.status,
            f.get_status_display(),
            f.source,
            f.verified_at,
            f.configuration_id,
        )
        for f in rows
    ]


def product_ids_for_brand(brand_id: UUID) -> list[UUID]:
    return list(Part.objects.filter(brand_id=brand_id).values_list("product_id", flat=True))


def conditions() -> dict[str, str]:
    return dict(Part.Condition.choices)


def choice_sets() -> dict[str, list[tuple[str, str]]]:
    from apps.parts.models import PartReference

    return {
        "condition": list(Part.Condition.choices),
        "grade": list(Part.Grade.choices),
        "tracking": list(Part.Tracking.choices),
        "reference": list(PartReference.Kind.choices),
        "fitment": list(Fitment.Status.choices),
    }


def popular_fallback(limit: int = 8) -> list[PartCard]:
    items = list(
        _public.public_queryset()
        .select_related("product", "brand")
        .order_by("-product__published_at")[:limit]
    )
    images = catalog.main_images([p.product_id for p in items])
    return [_card(p, images.get(p.product_id)) for p in items]


__all__ = [
    "FITMENT_LABELS",
    "PER_PAGE",
    "SORTS",
    "FitmentView",
    "PartCard",
    "PartDetail",
    "PartFilters",
    "ReferenceView",
    "add_reference",
    "cards_for_products",
    "FitmentRow",
    "choice_sets",
    "fitments_list",
    "product_ids_for_brand",
    "conditions",
    "create_part",
    "detail_by_product",
    "fitment_status_for",
    "normalize_reference",
    "part_id_for_product",
    "popular_fallback",
    "product_ids_by_reference",
    "remove_fitment",
    "remove_reference",
    "save_fitment",
    "search",
    "similar",
    "staff_cards",
    "staff_detail",
    "staff_list",
    "tracking_of",
    "update_part",
]
