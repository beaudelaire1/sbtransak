"""Référentiel automobile (SPEC §6.4, AUT-01 à AUT-03)."""

from django.db import models
from django.db.models.functions import Lower

from apps.autodata.domain.choices import BodyType, FeatureFamily, FuelType
from apps.core.models.base import BaseModel


class Make(BaseModel):
    name = models.CharField("constructeur", max_length=60)
    slug = models.SlugField(max_length=70, unique=True)

    class Meta:
        verbose_name = "constructeur"
        ordering = ["name"]
        permissions = [("manage_reference", "Gérer le référentiel automobile")]
        constraints = [models.UniqueConstraint(Lower("name"), name="make_name_ci_unique")]

    def __str__(self) -> str:
        return self.name


class VehicleModel(BaseModel):
    make = models.ForeignKey(Make, on_delete=models.PROTECT, related_name="models")
    name = models.CharField("modèle", max_length=80)
    slug = models.SlugField(max_length=90)

    class Meta:
        verbose_name = "modèle"
        ordering = ["make__name", "name"]
        constraints = [models.UniqueConstraint(fields=["make", "slug"], name="vehicle_model_unique")]

    def __str__(self) -> str:
        return f"{self.make.name} {self.name}"


class VehicleConfiguration(BaseModel):
    """Motorisation d'un modèle sur une plage d'années. Sert aux compatibilités des pièces."""

    model = models.ForeignKey(VehicleModel, on_delete=models.PROTECT, related_name="configurations")
    label = models.CharField("libellé", max_length=120)
    year_from = models.PositiveSmallIntegerField("de l'année")
    year_to = models.PositiveSmallIntegerField(
        "à l'année", null=True, blank=True, help_text="Vide si en cours"
    )
    engine_code = models.CharField("code moteur", max_length=30, blank=True)
    fuel_type = models.CharField("carburant", max_length=15, choices=FuelType.choices)
    engine_capacity_cc = models.PositiveIntegerField("cylindrée (cm³)", null=True, blank=True)
    power_kw = models.PositiveSmallIntegerField("puissance (kW)", null=True, blank=True)
    power_hp = models.PositiveSmallIntegerField("puissance (ch)", null=True, blank=True)
    body_type = models.CharField("carrosserie", max_length=15, choices=BodyType.choices, blank=True)
    source = models.CharField(max_length=60, default="manuel", help_text="Origine de la donnée (D-13)")

    class Meta:
        verbose_name = "configuration"
        ordering = ["model__make__name", "model__name", "year_from", "label"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(year_to__isnull=True) | models.Q(year_from__lte=models.F("year_to")),
                name="configuration_years_ordered",
            ),
            models.CheckConstraint(
                condition=models.Q(year_from__gte=1950, year_from__lte=2100), name="configuration_year_range"
            ),
            models.CheckConstraint(
                condition=models.Q(fuel_type__in=FuelType.values), name="configuration_fuel"
            ),
        ]

    def __str__(self) -> str:
        years = f"{self.year_from}–{self.year_to or ''}"
        return f"{self.model} {self.label} ({years})"

    def covers_year(self, year: int) -> bool:
        return self.year_from <= year and (self.year_to is None or year <= self.year_to)


class Feature(BaseModel):
    """Équipement : liste fermée, groupée par famille, utilisée pour filtrer (AUT-02)."""

    family = models.CharField("famille", max_length=12, choices=FeatureFamily.choices)
    name = models.CharField("équipement", max_length=80)
    slug = models.SlugField(max_length=90, unique=True)

    class Meta:
        verbose_name = "équipement"
        ordering = ["family", "name"]

    def __str__(self) -> str:
        return self.name
