"""Véhicule (SPEC §6.6). Une unité physique, suivie en stock en mode sériel (VEH-01)."""

from django.conf import settings
from django.db import models

from apps.autodata.api import BodyType, FuelType, Gearbox, Transmission
from apps.core.fsm import StatefulModel
from apps.core.models.base import BaseModel, StatusChangeBase, VersionedModel
from apps.core.money import amount_field
from apps.vehicles.domain.states import LIFECYCLE_MACHINE, Lifecycle


class Vehicle(StatefulModel, VersionedModel):
    STATE_MACHINE = LIFECYCLE_MACHINE
    HISTORY_MODEL = "vehicles.VehicleStatusChange"

    class Condition(models.TextChoices):
        NEW = "NEW", "Neuf"
        USED = "USED", "Occasion"

    product = models.OneToOneField("catalog.Product", on_delete=models.PROTECT, related_name="vehicle")
    # Clé composite (product_id, product_kind) → catalog_product(id, kind) : impose kind = VEHICLE (CAT-02).
    product_kind = models.CharField(max_length=10, default="VEHICLE", editable=False)
    model = models.ForeignKey("autodata.VehicleModel", on_delete=models.PROTECT, related_name="+")
    configuration = models.ForeignKey(
        "autodata.VehicleConfiguration", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    version_label = models.CharField("version", max_length=120, blank=True)
    condition = models.CharField("état", max_length=5, choices=Condition.choices)
    vin = models.CharField("VIN", max_length=17, null=True, blank=True, unique=True)
    registration_number = models.CharField("immatriculation", max_length=12, blank=True)
    year = models.PositiveSmallIntegerField("année", null=True, blank=True)
    first_registration_date = models.DateField("première mise en circulation", null=True, blank=True)
    mileage_km = models.PositiveIntegerField("kilométrage", null=True, blank=True)
    fuel_type = models.CharField("carburant", max_length=15, choices=FuelType.choices, blank=True)
    gearbox = models.CharField("boîte", max_length=10, choices=Gearbox.choices, blank=True)
    transmission = models.CharField(max_length=5, choices=Transmission.choices, blank=True)
    body_type = models.CharField("carrosserie", max_length=15, choices=BodyType.choices, blank=True)
    exterior_color = models.CharField("couleur extérieure", max_length=40, blank=True)
    interior_color = models.CharField("couleur intérieure", max_length=40, blank=True)
    doors = models.PositiveSmallIntegerField("portes", null=True, blank=True)
    seats = models.PositiveSmallIntegerField("places", null=True, blank=True)
    power_hp = models.PositiveSmallIntegerField("puissance (ch)", null=True, blank=True)
    fiscal_power = models.PositiveSmallIntegerField("puissance fiscale (CV)", null=True, blank=True)
    features = models.ManyToManyField("autodata.Feature", blank=True, related_name="+")
    commercial_warranty_months = models.PositiveSmallIntegerField(
        "garantie commerciale (mois)", null=True, blank=True
    )
    commercial_warranty_terms = models.TextField("conditions de garantie", blank=True)
    status = models.CharField(
        "cycle", max_length=12, choices=Lifecycle.choices, default=Lifecycle.PREPARATION
    )
    ready_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "véhicule"
        permissions = [
            ("mark_ready", "Passer un véhicule en préparation ou prêt à la vente"),
            ("withdraw", "Retirer un véhicule de la vente"),
        ]
        constraints = [
            models.CheckConstraint(condition=models.Q(product_kind="VEHICLE"), name="vehicle_product_kind"),
            models.CheckConstraint(
                condition=~models.Q(condition="USED") | (models.Q(vin__isnull=False) & ~models.Q(vin="")),
                name="vehicle_used_requires_vin",
            ),
            models.CheckConstraint(
                condition=models.Q(vin__isnull=True) | models.Q(vin__regex=r"^[A-HJ-NPR-Z0-9]{17}$"),
                name="vehicle_vin_format",
            ),
            models.CheckConstraint(condition=models.Q(status__in=Lifecycle.values), name="vehicle_lifecycle"),
            models.CheckConstraint(
                condition=models.Q(year__isnull=True) | models.Q(year__gte=1950, year__lte=2100),
                name="vehicle_year",
            ),
        ]
        indexes = [models.Index(fields=["status"]), models.Index(fields=["model", "year"])]

    def __str__(self) -> str:
        return f"{self.model} {self.version_label}".strip()


class VehicleStatusChange(StatusChangeBase):
    subject = models.ForeignKey(Vehicle, on_delete=models.PROTECT, related_name="status_changes")

    class Meta(StatusChangeBase.Meta):
        verbose_name = "historique du cycle"


class VehicleCostLine(BaseModel):
    """Frais rattachés : le coût de revient est leur somme, jamais stockée (VEH-05)."""

    class Kind(models.TextChoices):
        PURCHASE = "PURCHASE", "Achat"
        TRANSPORT = "TRANSPORT", "Transport"
        OCTROI_DE_MER = "OCTROI_DE_MER", "Octroi de mer"
        PREPARATION = "PREPARATION", "Préparation"
        INSPECTION = "INSPECTION", "Contrôle technique"
        REGISTRATION = "REGISTRATION", "Carte grise"
        OTHER = "OTHER", "Autre"

    vehicle = models.ForeignKey(Vehicle, on_delete=models.PROTECT, related_name="cost_lines")
    kind = models.CharField(max_length=15, choices=Kind.choices)
    amount = amount_field(verbose_name="montant")
    description = models.CharField(max_length=200, blank=True)
    supporting_file = models.ForeignKey(
        "core.StoredFile", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")

    class Meta:
        verbose_name = "ligne de coût"
        ordering = ["created_at"]
        constraints = [
            models.CheckConstraint(condition=models.Q(amount__gte=0), name="vehicle_cost_positive")
        ]
