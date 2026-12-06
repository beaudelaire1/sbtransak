from django.db import models

from apps.core.models.base import BaseModel, VersionedModel
from apps.core.money import amount_field


class Promotion(VersionedModel):
    """Remise datée sur des produits ou des catégories ; pas de cumul (CAT-07)."""

    class Kind(models.TextChoices):
        PERCENT = "PERCENT", "Pourcentage"
        AMOUNT = "AMOUNT", "Montant"

    name = models.CharField("nom", max_length=120)
    kind = models.CharField("type", max_length=10, choices=Kind.choices)
    value = amount_field(verbose_name="valeur")
    starts_at = models.DateTimeField("début")
    ends_at = models.DateTimeField("fin")
    is_active = models.BooleanField("active", default=True)

    class Meta:
        verbose_name = "promotion"
        ordering = ["-starts_at"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(ends_at__gt=models.F("starts_at")), name="promotion_dates"
            ),
            models.CheckConstraint(condition=models.Q(value__gt=0), name="promotion_value_positive"),
            models.CheckConstraint(
                condition=~models.Q(kind="PERCENT") | models.Q(value__lte=100), name="promotion_percent_max"
            ),
        ]

    def __str__(self) -> str:
        return self.name


class PromotionTarget(BaseModel):
    promotion = models.ForeignKey(Promotion, on_delete=models.CASCADE, related_name="targets")
    product = models.ForeignKey(
        "catalog.Product", on_delete=models.CASCADE, null=True, blank=True, related_name="+"
    )
    category = models.ForeignKey(
        "catalog.Category", on_delete=models.CASCADE, null=True, blank=True, related_name="+"
    )

    class Meta:
        verbose_name = "cible de promotion"
        constraints = [
            models.CheckConstraint(
                condition=(models.Q(product__isnull=False) & models.Q(category__isnull=True))
                | (models.Q(product__isnull=True) & models.Q(category__isnull=False)),
                name="promotion_target_exactly_one",
            ),
        ]
