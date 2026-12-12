"""Façade publique du module `vehicles`."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from django.db.models import Sum

from apps.catalog import api as catalog
from apps.vehicles.domain.states import (
    DisplayStatus,
    Lifecycle,
    display_status,
    readiness_problems,
    register_allocation_check,
)
from apps.vehicles.domain.vin import mask_plate, normalize_vin
from apps.vehicles.models import Vehicle, VehicleCostLine
from apps.vehicles.selectors import public as _public
from apps.vehicles.selectors.public import PER_PAGE, SORTS, VehicleFilters
from apps.vehicles.services.vehicles import (
    add_cost_line,
    back_to_preparation,
    create_vehicle,
    mark_ready,
    record_purchase_cost,
    remove_cost_line,
    restore,
    update_vehicle,
    withdraw,
)


@dataclass(frozen=True, slots=True)
class VehicleCard:
    """Carte publique : jamais de VIN ni d'immatriculation complète (VEH-06)."""

    id: UUID
    product_id: UUID
    slug: str
    title: str
    make_name: str
    model_name: str
    version_label: str
    condition: str
    condition_label: str
    year: int | None
    mileage_km: int | None
    fuel_label: str
    gearbox_label: str
    body_label: str
    power_hp: int | None
    lifecycle: str
    list_price: Decimal
    discount: Decimal
    effective_price: Decimal
    image: catalog.ImageView | None
    commercial_warranty_months: int | None

    @property
    def is_discounted(self) -> bool:
        return self.discount > 0


@dataclass(frozen=True, slots=True)
class CostLineView:
    id: UUID
    kind: str
    kind_label: str
    amount: Decimal
    description: str
    recorded_at: datetime


@dataclass(frozen=True, slots=True)
class VehicleDetail:
    card: VehicleCard
    product: catalog.ProductView
    model_id: UUID
    make_slug: str
    model_slug: str
    configuration_id: UUID | None
    configuration_label: str
    first_registration_date: date | None
    transmission_label: str
    exterior_color: str
    interior_color: str
    doors: int | None
    seats: int | None
    fiscal_power: int | None
    commercial_warranty_terms: str
    features: tuple[tuple[str, tuple[str, ...]], ...]
    feature_ids: tuple[UUID, ...]
    masked_plate: str
    version: int
    lifecycle_label: str
    ready_at: datetime | None


@dataclass(frozen=True, slots=True)
class VehicleStaffView:
    """Fiche de gestion. `vin`, immatriculation et coûts ne sont jamais rendus sur le site public."""

    detail: VehicleDetail
    vin: str
    registration_number: str
    fuel_type: str
    gearbox: str
    transmission: str
    body_type: str
    cost_lines: tuple[CostLineView, ...]
    cost_price: Decimal | None
    readiness_problems: tuple[str, ...]
    allowed_transitions: tuple[str, ...]


def _card(v: Vehicle, image=None, discount: Decimal | None = None) -> VehicleCard:
    p = v.product
    discount = getattr(v, "discount", discount if discount is not None else Decimal("0"))
    return VehicleCard(
        id=v.pk,
        product_id=v.product_id,
        slug=p.slug,
        title=p.title,
        make_name=v.model.make.name,
        model_name=v.model.name,
        version_label=v.version_label,
        condition=v.condition,
        condition_label=v.get_condition_display(),
        year=v.year,
        mileage_km=v.mileage_km,
        fuel_label=v.get_fuel_type_display() if v.fuel_type else "",
        gearbox_label=v.get_gearbox_display() if v.gearbox else "",
        body_label=v.get_body_type_display() if v.body_type else "",
        power_hp=v.power_hp,
        lifecycle=v.status,
        list_price=p.list_price,
        discount=discount,
        effective_price=p.list_price - discount,
        image=image,
        commercial_warranty_months=v.commercial_warranty_months,
    )


def search(filters: VehicleFilters, page: int = 1):
    """Page de résultats publics : (page, cartes)."""
    page_obj = _public.search(filters, page)
    vehicles = list(page_obj.object_list)
    images = catalog.main_images([v.product_id for v in vehicles])
    return page_obj, [_card(v, images.get(v.product_id)) for v in vehicles]


def facets() -> dict:
    return _public.facets()


def choices() -> dict[str, dict[str, str]]:
    """Libellés des listes fermées, pour les filtres publics et les formulaires."""
    from apps.autodata import api as autodata

    return {
        "fuel": dict(autodata.FuelType.choices),
        "gearbox": dict(autodata.Gearbox.choices),
        "transmission": dict(autodata.Transmission.choices),
        "body": dict(autodata.BodyType.choices),
        "condition": dict(Vehicle.Condition.choices),
        "cost": dict(VehicleCostLine.Kind.choices),
    }


def _detail(v: Vehicle) -> VehicleDetail:
    product = catalog.get_product(v.product_id)
    groups: dict[str, list[str]] = {}
    for f in v.features.all().order_by("family", "name"):
        groups.setdefault(f.get_family_display(), []).append(f.name)
    card = _card(v, product.main_image, discount=product.price.discount)
    return VehicleDetail(
        card=card,
        product=product,
        model_id=v.model_id,
        make_slug=v.model.make.slug,
        model_slug=v.model.slug,
        configuration_id=v.configuration_id,
        configuration_label=str(v.configuration.label) if v.configuration_id else "",
        first_registration_date=v.first_registration_date,
        transmission_label=v.get_transmission_display() if v.transmission else "",
        exterior_color=v.exterior_color,
        interior_color=v.interior_color,
        doors=v.doors,
        seats=v.seats,
        fiscal_power=v.fiscal_power,
        commercial_warranty_terms=v.commercial_warranty_terms,
        features=tuple((k, tuple(vals)) for k, vals in groups.items()),
        feature_ids=tuple(v.features.values_list("pk", flat=True)),
        masked_plate=mask_plate(v.registration_number),
        version=v.version,
        lifecycle_label=v.get_status_display(),
        ready_at=v.ready_at,
    )


def _qs():
    return Vehicle.objects.select_related("product", "model__make", "configuration")


def detail_by_product(product_id: UUID) -> VehicleDetail | None:
    v = _qs().filter(product_id=product_id).first()
    return _detail(v) if v else None


def staff_view(vehicle_id: UUID, *, with_costs: bool) -> VehicleStaffView:
    v = _qs().get(pk=vehicle_id)
    lines = (
        tuple(
            CostLineView(
                id=line.pk,
                kind=line.kind,
                kind_label=line.get_kind_display(),
                amount=line.amount,
                description=line.description,
                recorded_at=line.created_at,
            )
            for line in v.cost_lines.all()
        )
        if with_costs
        else ()
    )
    cost = (v.cost_lines.aggregate(s=Sum("amount"))["s"] or Decimal("0")) if with_costs else None
    return VehicleStaffView(
        detail=_detail(v),
        vin=v.vin or "",
        registration_number=v.registration_number,
        fuel_type=v.fuel_type,
        gearbox=v.gearbox,
        transmission=v.transmission,
        body_type=v.body_type,
        cost_lines=lines,
        cost_price=cost,
        readiness_problems=tuple(readiness_problems(v)) if v.status == Lifecycle.PREPARATION else (),
        allowed_transitions=tuple(Vehicle.STATE_MACHINE.allowed_targets(v.status)),
    )


def vehicle_id_for_product(product_id: UUID) -> UUID | None:
    return Vehicle.objects.filter(product_id=product_id).values_list("pk", flat=True).first()


def cost_price(product_id: UUID) -> Decimal:
    """Coût de revient = somme des lignes de coût (VEH-05). Lecture réservée à `catalog.view_costs`."""
    return VehicleCostLine.objects.filter(vehicle__product_id=product_id).aggregate(s=Sum("amount"))[
        "s"
    ] or Decimal("0")


def staff_list(*, q: str = "", lifecycle: str = "", status: str = ""):
    qs = _qs().order_by("-created_at")
    if lifecycle:
        qs = qs.filter(status=lifecycle)
    if status:
        qs = qs.filter(product__status=status)
    if q:
        from django.db.models import Q

        norm = q.strip().upper().replace(" ", "")
        qs = qs.filter(
            Q(product__title__icontains=q)
            | Q(product__sku__iexact=q.strip())
            | Q(vin__icontains=norm)
            | Q(registration_number__icontains=q.strip().upper())
            | Q(model__name__icontains=q)
            | Q(model__make__name__icontains=q)
        )
    return qs


def staff_cards(qs) -> list[tuple[VehicleCard, Vehicle]]:
    vehicles = list(qs)
    images = catalog.main_images([v.product_id for v in vehicles])
    return [(_card(v, images.get(v.product_id)), v) for v in vehicles]


def similar(product_id: UUID, limit: int = 4) -> list[VehicleCard]:
    v = _qs().filter(product_id=product_id).first()
    if v is None:
        return []
    items = _public.similar(v, limit)
    images = catalog.main_images([i.product_id for i in items])
    return [_card(i, images.get(i.product_id)) for i in items]


def product_ids_for_model(model_id: UUID) -> list[UUID]:
    return list(Vehicle.objects.filter(model_id=model_id).values_list("product_id", flat=True))


def published_count() -> int:
    return _public.public_queryset().count()


def public_counts_by_make() -> dict[str, int]:
    """Nombre de véhicules visibles au public, par slug de marque."""
    from django.db.models import Count

    rows = _public.public_queryset().values("model__make__slug").annotate(n=Count("pk"))
    return {r["model__make__slug"]: r["n"] for r in rows}


def latest(limit: int = 8) -> list[VehicleCard]:
    qs = (
        _public.public_queryset()
        .select_related("product", "model__make")
        .order_by("-product__published_at")[:limit]
    )
    items = list(qs)
    images = catalog.main_images([v.product_id for v in items])
    return [_card(v, images.get(v.product_id)) for v in items]


def cards_for_products(product_ids) -> dict[UUID, VehicleCard]:
    items = list(
        _public.public_queryset()
        .select_related("product", "model__make")
        .filter(product_id__in=list(product_ids))
    )
    images = catalog.main_images([v.product_id for v in items])
    return {v.product_id: _card(v, images.get(v.product_id)) for v in items}


def lifecycle_of(product_ids) -> dict[UUID, str]:
    return dict(Vehicle.objects.filter(product_id__in=list(product_ids)).values_list("product_id", "status"))


def product_ids_in_lifecycle(status: str) -> list[UUID]:
    return list(Vehicle.objects.filter(status=status).values_list("product_id", flat=True))


def ready_dates(product_ids) -> dict[UUID, datetime]:
    """Date de mise en vente (`ready_at`) par produit, pour la durée de vente (SPEC §9.6)."""
    return dict(
        Vehicle.objects.filter(product_id__in=list(product_ids), ready_at__isnull=False).values_list(
            "product_id", "ready_at"
        )
    )


__all__ = [
    "product_ids_in_lifecycle",
    "ready_dates",
    "PER_PAGE",
    "SORTS",
    "CostLineView",
    "DisplayStatus",
    "Lifecycle",
    "VehicleCard",
    "VehicleDetail",
    "VehicleFilters",
    "VehicleStaffView",
    "add_cost_line",
    "back_to_preparation",
    "cards_for_products",
    "choices",
    "cost_price",
    "create_vehicle",
    "detail_by_product",
    "display_status",
    "facets",
    "latest",
    "public_counts_by_make",
    "lifecycle_of",
    "mark_ready",
    "normalize_vin",
    "product_ids_for_model",
    "published_count",
    "record_purchase_cost",
    "register_allocation_check",
    "remove_cost_line",
    "restore",
    "search",
    "similar",
    "staff_cards",
    "staff_list",
    "staff_view",
    "update_vehicle",
    "vehicle_id_for_product",
    "withdraw",
]
