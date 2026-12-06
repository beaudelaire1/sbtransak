from django.db import models
from django.db.models.functions import Lower

from apps.core.models.base import BaseModel


class Category(BaseModel):
    """Arbre de catégories (CAT-03). `path` matérialise la lignée pour les promotions par catégorie."""

    class Kind(models.TextChoices):
        VEHICLE = "VEHICLE", "Véhicules"
        PART = "PART", "Pièces"

    parent = models.ForeignKey(
        "self", on_delete=models.PROTECT, null=True, blank=True, related_name="children"
    )
    name = models.CharField("nom", max_length=80)
    slug = models.SlugField(max_length=90)
    kind = models.CharField("type", max_length=10, choices=Kind.choices)
    position = models.PositiveSmallIntegerField(default=0)
    path = models.CharField(max_length=500, editable=False, db_index=True)

    class Meta:
        verbose_name = "catégorie"
        ordering = ["kind", "path"]
        constraints = [
            models.UniqueConstraint(fields=["parent", "slug"], name="category_slug_unique"),
            models.UniqueConstraint(
                fields=["slug"], condition=models.Q(parent__isnull=True), name="category_root_slug_unique"
            ),
            models.CheckConstraint(condition=models.Q(kind__in=["VEHICLE", "PART"]), name="category_kind"),
        ]

    def __str__(self) -> str:
        return self.name

    @property
    def depth(self) -> int:
        return self.path.count("/") - 1 if self.path else 0


class Brand(BaseModel):
    """Marque de fabricant de pièces. `oem_make` quand la marque est un constructeur."""

    name = models.CharField("marque", max_length=80)
    slug = models.SlugField(max_length=90, unique=True)
    oem_make = models.ForeignKey(
        "autodata.Make", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )

    class Meta:
        verbose_name = "marque"
        ordering = ["name"]
        constraints = [models.UniqueConstraint(Lower("name"), name="brand_name_ci_unique")]

    def __str__(self) -> str:
        return self.name
