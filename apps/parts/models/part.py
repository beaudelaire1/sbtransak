"""Pièce, références et compatibilités (SPEC §6.7)."""

from django.conf import settings
from django.contrib.postgres.indexes import GinIndex, OpClass
from django.db import models

from apps.core.models.base import BaseModel, VersionedModel


class Part(VersionedModel):
    class Condition(models.TextChoices):
        NEW = "NEW", "Neuve"
        USED = "USED", "Occasion"
        REFURBISHED = "REFURBISHED", "Reconditionnée"

    class Grade(models.TextChoices):
        A = "A", "A · très bon état"
        B = "B", "B · bon état, traces d'usage"
        C = "C", "C · état d'usage marqué"

    class Tracking(models.TextChoices):
        BULK = "BULK", "En quantité (vrac)"
        SERIAL = "SERIAL", "Unité individualisée"

    product = models.OneToOneField("catalog.Product", on_delete=models.PROTECT, related_name="part")
    product_kind = models.CharField(max_length=10, default="PART", editable=False)
    brand = models.ForeignKey(
        "catalog.Brand", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    condition = models.CharField("état", max_length=12, choices=Condition.choices)
    condition_grade = models.CharField("grade", max_length=1, choices=Grade.choices, blank=True)
    tracking = models.CharField("suivi", max_length=6, choices=Tracking.choices)
    technical_description = models.TextField("description technique", blank=True)
    customs_code = models.CharField("code douanier", max_length=12, blank=True)
    donor_vin = models.CharField("VIN du véhicule donneur", max_length=17, blank=True)
    commercial_warranty_months = models.PositiveSmallIntegerField(
        "garantie commerciale (mois)", null=True, blank=True
    )
    commercial_warranty_terms = models.TextField("conditions de garantie", blank=True)

    class Meta:
        verbose_name = "pièce"
        permissions = [("manage_fitments", "Gérer et vérifier les compatibilités")]
        constraints = [
            models.CheckConstraint(condition=models.Q(product_kind="PART"), name="part_product_kind"),
            models.CheckConstraint(
                condition=models.Q(condition__in=["NEW", "USED", "REFURBISHED"]), name="part_condition"
            ),
            models.CheckConstraint(condition=models.Q(tracking__in=["BULK", "SERIAL"]), name="part_tracking"),
            models.CheckConstraint(
                condition=models.Q(condition_grade="") | ~models.Q(condition="NEW"),
                name="part_grade_not_for_new",
            ),
        ]

    def __str__(self) -> str:
        return str(self.product_id)


class PartReference(BaseModel):
    class Kind(models.TextChoices):
        OEM = "OEM", "Référence constructeur (OEM)"
        MANUFACTURER = "MANUFACTURER", "Référence fabricant"

    part = models.ForeignKey(Part, on_delete=models.CASCADE, related_name="references")
    kind = models.CharField(max_length=12, choices=Kind.choices)
    value = models.CharField("référence", max_length=60)
    normalized = models.CharField(max_length=60, db_index=True)

    class Meta:
        verbose_name = "référence"
        ordering = ["kind", "value"]
        constraints = [
            models.UniqueConstraint(fields=["part", "kind", "normalized"], name="part_reference_unique"),
            models.CheckConstraint(condition=~models.Q(normalized=""), name="part_reference_not_empty"),
        ]
        indexes = [GinIndex(OpClass("normalized", name="gin_trgm_ops"), name="part_reference_trgm_idx")]


class Fitment(BaseModel):
    """Compatibilité pièce ↔ configuration, avec niveau de confiance (PRT-04 à PRT-06)."""

    class Status(models.TextChoices):
        CONFIRMED = "CONFIRMED", "Confirmée"
        INDICATIVE = "INDICATIVE", "Indicative"
        UNVERIFIED = "UNVERIFIED", "Non vérifiée"

    part = models.ForeignKey(Part, on_delete=models.CASCADE, related_name="fitments")
    configuration = models.ForeignKey(
        "autodata.VehicleConfiguration", on_delete=models.PROTECT, related_name="+"
    )
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.UNVERIFIED)
    source = models.CharField(max_length=200, blank=True)
    verified_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    verified_at = models.DateTimeField(null=True, blank=True)
    notes = models.CharField(max_length=300, blank=True)

    class Meta:
        verbose_name = "compatibilité"
        constraints = [
            models.UniqueConstraint(fields=["part", "configuration"], name="fitment_unique"),
            models.CheckConstraint(
                condition=models.Q(status__in=["CONFIRMED", "INDICATIVE", "UNVERIFIED"]),
                name="fitment_status",
            ),
            models.CheckConstraint(
                condition=~models.Q(status="CONFIRMED")
                | (~models.Q(source="") & models.Q(verified_by__isnull=False, verified_at__isnull=False)),
                name="fitment_confirmed_is_sourced",
            ),
        ]
