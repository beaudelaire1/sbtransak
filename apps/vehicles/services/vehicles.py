"""Cas d'usage des véhicules (VEH-01 à VEH-05, SPEC §7.2)."""

from __future__ import annotations

from decimal import Decimal
from typing import Any
from uuid import UUID

from apps.autodata import api as autodata
from apps.catalog import api as catalog
from apps.core import time
from apps.core.errors import BusinessRuleViolation
from apps.core.usecase import UseCaseContext, use_case
from apps.vehicles.domain.states import Lifecycle
from apps.vehicles.domain.vin import normalize_plate, normalize_vin
from apps.vehicles.events import VehicleReady
from apps.vehicles.models import Vehicle, VehicleCostLine

TECH_FIELDS = (
    "model_id",
    "configuration_id",
    "version_label",
    "condition",
    "year",
    "first_registration_date",
    "mileage_km",
    "fuel_type",
    "gearbox",
    "transmission",
    "body_type",
    "exterior_color",
    "interior_color",
    "doors",
    "seats",
    "power_hp",
    "fiscal_power",
    "commercial_warranty_months",
    "commercial_warranty_terms",
)


def _clean(data: dict[str, Any]) -> dict[str, Any]:
    values = {k: data[k] for k in TECH_FIELDS if k in data}
    try:
        vin = normalize_vin(data.get("vin") or "")
    except ValueError as exc:
        raise BusinessRuleViolation("vin", str(exc), field="vin") from exc
    values["vin"] = vin or None
    values["registration_number"] = normalize_plate(data.get("registration_number") or "")
    if values.get("condition") == Vehicle.Condition.USED and not vin:
        raise BusinessRuleViolation(
            "vin_required", "Le VIN est obligatoire pour un véhicule d'occasion.", field="vin"
        )
    if values.get("mileage_km") is not None and values["mileage_km"] < 0:
        raise BusinessRuleViolation("mileage", "Kilométrage invalide.", field="mileage_km")
    conf_id = values.get("configuration_id")
    if conf_id and autodata.get_configuration(conf_id).model_id != values.get("model_id"):
        raise BusinessRuleViolation(
            "configuration", "Cette motorisation n'appartient pas au modèle choisi.", field="configuration"
        )
    return values


def _check_vin_unique(vin: str | None, exclude: UUID | None = None) -> None:
    if vin and Vehicle.objects.filter(vin=vin).exclude(pk=exclude).exists():
        raise BusinessRuleViolation(
            "vin_duplicate", "Ce VIN est déjà enregistré sur un autre véhicule.", field="vin"
        )


def _search_terms(vehicle: Vehicle) -> str:
    model = autodata.get_model(vehicle.model_id)
    parts = [
        model.make_name,
        model.name,
        vehicle.version_label,
        str(vehicle.year or ""),
        vehicle.get_fuel_type_display() if vehicle.fuel_type else "",
        vehicle.get_body_type_display() if vehicle.body_type else "",
        vehicle.exterior_color,
    ]
    return " ".join(p for p in parts if p)


@use_case(permission="catalog.change_product", audit="vehicles.vehicle.create")
def create_vehicle(
    ctx: UseCaseContext,
    *,
    title: str,
    category_id: UUID | None,
    description: str = "",
    list_price: Decimal = Decimal("0"),
    sku: str = "",
    data: dict[str, Any],
    feature_ids: list[UUID] | None = None,
) -> Vehicle:
    values = _clean(data)
    _check_vin_unique(values["vin"])
    product_id = catalog.create_product(
        ctx,
        kind="VEHICLE",
        title=title,
        category_id=category_id,
        description=description,
        list_price=list_price,
        sku=sku,
    )
    vehicle = Vehicle.objects.create(product_id=product_id, **values)
    if feature_ids:
        vehicle.features.set(feature_ids)
    catalog.refresh_search(product_id, _search_terms(vehicle))
    ctx.audit(vehicle, title=title, condition=values.get("condition"), product_id=str(product_id))
    return vehicle


@use_case(permission="catalog.change_product", audit="vehicles.vehicle.update")
def update_vehicle(
    ctx: UseCaseContext,
    *,
    vehicle_id: UUID,
    expected_version: int,
    product_version: int,
    title: str,
    category_id: UUID | None,
    description: str,
    tax_category: str = "STANDARD",
    slug: str | None = None,
    data: dict[str, Any],
    feature_ids: list[UUID] | None = None,
) -> Vehicle:
    vehicle = Vehicle.objects.select_for_update().get(pk=vehicle_id)
    values = _clean(data)
    _check_vin_unique(values["vin"], exclude=vehicle.pk)
    catalog.update_details(
        ctx,
        product_id=vehicle.product_id,
        expected_version=product_version,
        title=title,
        category_id=category_id,
        description=description,
        tax_category=tax_category,
        slug=slug,
    )
    for k, v in values.items():
        setattr(vehicle, k, v)
    vehicle.save_versioned(expected_version=expected_version, update_fields=list(values))
    if feature_ids is not None:
        vehicle.features.set(feature_ids)
    catalog.refresh_search(vehicle.product_id, _search_terms(vehicle))
    ctx.audit(vehicle, **{k: str(v) for k, v in values.items()})
    return vehicle


@use_case(permission="catalog.manage_costs", audit="vehicles.cost.add")
def add_cost_line(
    ctx: UseCaseContext, *, vehicle_id: UUID, kind: str, amount: Decimal, description: str = ""
) -> VehicleCostLine:
    vehicle = Vehicle.objects.select_for_update().get(pk=vehicle_id)
    if amount < 0:
        raise BusinessRuleViolation("amount", "Le montant ne peut pas être négatif.", field="amount")
    if kind == VehicleCostLine.Kind.PURCHASE and vehicle.cost_lines.filter(kind=kind).exists():
        raise BusinessRuleViolation("purchase_once", "Le prix d'achat est déjà saisi.", field="kind")
    line = VehicleCostLine.objects.create(
        vehicle=vehicle, kind=kind, amount=amount, description=description.strip(), recorded_by=ctx.actor
    )
    ctx.audit(vehicle, cost_kind=kind, amount=str(amount))
    return line


def record_purchase_cost(
    ctx: UseCaseContext, *, product_id: UUID, amount: Decimal, landed: Decimal, reference: str
) -> None:
    """Coût d'achat d'un véhicule reçu (réception, achat direct), dans la transaction de l'entrée en
    stock. La permission est celle du cas d'usage appelant. Un prix d'achat déjà saisi n'est pas doublé."""
    vehicle = Vehicle.objects.select_for_update().filter(product_id=product_id).first()
    if vehicle is None or ctx.actor is None:
        return
    if not vehicle.cost_lines.filter(kind=VehicleCostLine.Kind.PURCHASE).exists():
        VehicleCostLine.objects.create(
            vehicle=vehicle,
            kind=VehicleCostLine.Kind.PURCHASE,
            amount=amount,
            description=f"Achat ({reference})"[:200],
            recorded_by=ctx.actor,
        )
    if landed > 0:
        VehicleCostLine.objects.create(
            vehicle=vehicle,
            kind=VehicleCostLine.Kind.OTHER,
            amount=landed,
            description=f"Frais d'approche ({reference})"[:200],
            recorded_by=ctx.actor,
        )


@use_case(permission="catalog.manage_costs", audit="vehicles.cost.remove")
def remove_cost_line(ctx: UseCaseContext, *, line_id: UUID) -> None:
    line = VehicleCostLine.objects.select_related("vehicle").get(pk=line_id)
    vehicle = Vehicle.objects.select_for_update().get(pk=line.vehicle_id)
    if vehicle.status == Lifecycle.READY and line.kind == VehicleCostLine.Kind.PURCHASE:
        raise BusinessRuleViolation(
            "purchase_locked", "Repassez le véhicule en préparation pour corriger le prix d'achat."
        )
    ctx.audit(vehicle, cost_removed=line.kind, amount=str(line.amount))
    line.delete()


@use_case(permission="vehicles.mark_ready", audit="vehicles.vehicle.ready")
def mark_ready(ctx: UseCaseContext, *, vehicle_id: UUID) -> Vehicle:
    vehicle = Vehicle.objects.select_for_update().get(pk=vehicle_id)
    vehicle.transition_to(Lifecycle.READY, ctx=ctx)
    vehicle.ready_at = time.now()
    vehicle.save(update_fields=["ready_at", "updated_at"])
    ctx.audit(vehicle, status="READY")
    ctx.emit(VehicleReady(vehicle_id=vehicle.pk, product_id=vehicle.product_id))
    return vehicle


@use_case(permission="vehicles.mark_ready", audit="vehicles.vehicle.back_to_preparation")
def back_to_preparation(ctx: UseCaseContext, *, vehicle_id: UUID, reason: str) -> Vehicle:
    vehicle = Vehicle.objects.select_for_update().get(pk=vehicle_id)
    vehicle.transition_to(Lifecycle.PREPARATION, ctx=ctx, reason=reason)
    catalog.unpublish(_system(ctx), vehicle.product_id, reason="Véhicule repassé en préparation")
    ctx.audit(vehicle, status="PREPARATION", reason=reason)
    return vehicle


@use_case(permission="vehicles.withdraw", audit="vehicles.vehicle.withdraw")
def withdraw(ctx: UseCaseContext, *, vehicle_id: UUID, reason: str) -> Vehicle:
    vehicle = Vehicle.objects.select_for_update().get(pk=vehicle_id)
    vehicle.transition_to(Lifecycle.WITHDRAWN, ctx=ctx, reason=reason)
    catalog.unpublish(_system(ctx), vehicle.product_id, reason="Véhicule retiré de la vente")
    ctx.audit(vehicle, status="WITHDRAWN", reason=reason)
    return vehicle


@use_case(permission="vehicles.withdraw", audit="vehicles.vehicle.restore")
def restore(ctx: UseCaseContext, *, vehicle_id: UUID, reason: str = "") -> Vehicle:
    vehicle = Vehicle.objects.select_for_update().get(pk=vehicle_id)
    vehicle.transition_to(Lifecycle.PREPARATION, ctx=ctx, reason=reason)
    ctx.audit(vehicle, status="PREPARATION")
    return vehicle


def _system(ctx: UseCaseContext) -> UseCaseContext:
    """Dépublication imposée par le cycle : effet système, l'événement garde le request_id."""
    from apps.core.usecase import UseCaseContext as Ctx

    sys_ctx = Ctx.system()
    sys_ctx.request_id = ctx.request_id
    sys_ctx.events = ctx.events  # les événements partent dans la même transaction
    return sys_ctx
