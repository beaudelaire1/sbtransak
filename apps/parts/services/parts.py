"""Cas d'usage des pièces (PRT-01 à PRT-08)."""

from __future__ import annotations

from decimal import Decimal
from typing import Any
from uuid import UUID

from apps.autodata import api as autodata
from apps.catalog import api as catalog
from apps.core import time
from apps.core.errors import BusinessRuleViolation
from apps.core.usecase import UseCaseContext, use_case
from apps.parts.domain.references import normalize_reference
from apps.parts.models import Fitment, Part, PartReference

FIELDS = (
    "brand_id", "condition", "condition_grade", "tracking", "technical_description", "customs_code",
    "donor_vin", "commercial_warranty_months", "commercial_warranty_terms",
)  # fmt: skip


def _clean(data: dict[str, Any], *, unique_item: bool) -> dict[str, Any]:
    values = {k: data.get(k) for k in FIELDS if k in data}
    for k in (
        "condition_grade",
        "technical_description",
        "customs_code",
        "donor_vin",
        "commercial_warranty_terms",
    ):
        values[k] = (values.get(k) or "").strip()
    values["donor_vin"] = values["donor_vin"].upper().replace(" ", "")
    condition = values.get("condition")
    if condition == Part.Condition.NEW:
        values["condition_grade"] = ""
    if condition == Part.Condition.USED and unique_item:
        values["tracking"] = Part.Tracking.SERIAL  # BR-24 : une pièce d'occasion unique est sérielle
    if not values.get("tracking"):
        values["tracking"] = Part.Tracking.BULK
    return values


def _search_terms(part: Part) -> str:
    refs = list(part.references.values_list("value", "normalized"))
    brand = catalog.brands()
    brand_name = next((b.name for b in brand if b.id == part.brand_id), "")
    return " ".join([brand_name, part.get_condition_display(), *[v for pair in refs for v in pair]])


@use_case(permission="catalog.change_product", audit="parts.part.create")
def create_part(
    ctx: UseCaseContext,
    *,
    title: str,
    category_id: UUID | None,
    description: str = "",
    list_price: Decimal = Decimal("0"),
    sku: str = "",
    data: dict[str, Any],
    unique_item: bool = False,
    references: list[tuple[str, str]] | None = None,
) -> Part:
    values = _clean(data, unique_item=unique_item)
    product_id = catalog.create_product(
        ctx,
        kind="PART",
        title=title,
        category_id=category_id,
        description=description,
        list_price=list_price,
        sku=sku,
    )
    part = Part.objects.create(product_id=product_id, **values)
    for kind, value in references or []:
        _add_reference(part, kind, value)
    catalog.refresh_search(product_id, _search_terms(part))
    ctx.audit(
        part,
        title=title,
        condition=values.get("condition"),
        tracking=values.get("tracking"),
        product_id=str(product_id),
    )
    return part


@use_case(permission="catalog.change_product", audit="parts.part.update")
def update_part(
    ctx: UseCaseContext,
    *,
    part_id: UUID,
    expected_version: int,
    product_version: int,
    title: str,
    category_id: UUID | None,
    description: str,
    tax_category: str = "STANDARD",
    slug: str | None = None,
    data: dict[str, Any],
) -> Part:
    part = Part.objects.select_for_update().get(pk=part_id)
    values = _clean(data, unique_item=part.tracking == Part.Tracking.SERIAL)
    if values["tracking"] != part.tracking:
        raise BusinessRuleViolation(
            "tracking_locked", "Le mode de suivi ne change pas après création.", field="tracking"
        )
    catalog.update_details(
        ctx,
        product_id=part.product_id,
        expected_version=product_version,
        title=title,
        category_id=category_id,
        description=description,
        tax_category=tax_category,
        slug=slug,
    )
    for k, v in values.items():
        setattr(part, k, v)
    part.save_versioned(expected_version=expected_version, update_fields=list(values))
    catalog.refresh_search(part.product_id, _search_terms(part))
    ctx.audit(part, **{k: str(v) for k, v in values.items()})
    return part


def _add_reference(part: Part, kind: str, value: str) -> PartReference:
    normalized = normalize_reference(value)
    if not normalized:
        raise BusinessRuleViolation("reference_empty", "Référence vide.", field="value")
    if part.references.filter(kind=kind, normalized=normalized).exists():
        raise BusinessRuleViolation(
            "reference_duplicate", "Cette référence est déjà enregistrée.", field="value"
        )
    return PartReference.objects.create(part=part, kind=kind, value=value.strip()[:60], normalized=normalized)


@use_case(permission="catalog.change_product", audit="parts.reference.add")
def add_reference(ctx: UseCaseContext, *, part_id: UUID, kind: str, value: str) -> PartReference:
    part = Part.objects.select_for_update().get(pk=part_id)
    ref = _add_reference(part, kind, value)
    catalog.refresh_search(part.product_id, _search_terms(part))
    ctx.audit(part, reference_added=f"{kind}:{ref.value}")
    return ref


@use_case(permission="catalog.change_product", audit="parts.reference.remove")
def remove_reference(ctx: UseCaseContext, *, reference_id: UUID) -> None:
    ref = PartReference.objects.select_related("part").get(pk=reference_id)
    part = ref.part
    ctx.audit(part, reference_removed=f"{ref.kind}:{ref.value}")
    ref.delete()
    catalog.refresh_search(part.product_id, _search_terms(part))


@use_case(permission="parts.manage_fitments", audit="parts.fitment.save")
def save_fitment(
    ctx: UseCaseContext,
    *,
    part_id: UUID,
    configuration_id: UUID,
    status: str,
    source: str = "",
    notes: str = "",
) -> Fitment:
    """PRT-05 : une compatibilité confirmée porte une source, une date et un auteur de vérification."""
    autodata.get_configuration(configuration_id)
    source = source.strip()
    verified = {}
    if status == Fitment.Status.CONFIRMED:
        if not source:
            raise BusinessRuleViolation(
                "source_required", "Indiquez la source qui confirme la compatibilité.", field="source"
            )
        verified = {"verified_by": ctx.actor, "verified_at": time.now()}
    else:
        verified = {"verified_by": None, "verified_at": None}
    fitment, created = Fitment.objects.update_or_create(
        part_id=part_id,
        configuration_id=configuration_id,
        defaults={"status": status, "source": source[:200], "notes": notes.strip()[:300], **verified},
    )
    ctx.audit(
        ("parts.Part", str(part_id)),
        configuration=str(configuration_id),
        fitment_status=status,
        created=created,
    )
    return fitment


@use_case(permission="parts.manage_fitments", audit="parts.fitment.remove")
def remove_fitment(ctx: UseCaseContext, *, fitment_id: UUID) -> None:
    fitment = Fitment.objects.get(pk=fitment_id)
    ctx.audit(("parts.Part", str(fitment.part_id)), fitment_removed=str(fitment.configuration_id))
    fitment.delete()
