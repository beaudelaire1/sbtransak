from django.contrib.postgres.indexes import GinIndex
from django.contrib.postgres.search import SearchVectorField
from django.db import models

from apps.catalog.domain.states import PUBLICATION_MACHINE, PublicationStatus
from apps.core.fsm import StatefulModel
from apps.core.models.base import BaseModel, StatusChangeBase, VersionedModel
from apps.core.money import amount_field


class Product(StatefulModel, VersionedModel):
    """Produit vendable : véhicule ou pièce, jamais les deux (CAT-01, CAT-02)."""

    STATE_MACHINE = PUBLICATION_MACHINE
    HISTORY_MODEL = "catalog.ProductStatusChange"

    class Kind(models.TextChoices):
        VEHICLE = "VEHICLE", "Véhicule"
        PART = "PART", "Pièce"

    class TaxCategory(models.TextChoices):
        STANDARD = "STANDARD", "Taux normal"
        REDUCED = "REDUCED", "Taux réduit"
        EXEMPT = "EXEMPT", "Exonéré"

    kind = models.CharField(max_length=10, choices=Kind.choices)
    sku = models.CharField("référence interne", max_length=40, unique=True)
    title = models.CharField("titre", max_length=160)
    slug = models.SlugField(max_length=180, unique=True)
    description = models.TextField(blank=True)
    category = models.ForeignKey("catalog.Category", on_delete=models.PROTECT, null=True, blank=True)
    list_price = amount_field(verbose_name="prix catalogue TTC")
    tax_category = models.CharField(max_length=10, choices=TaxCategory.choices, default=TaxCategory.STANDARD)
    status = models.CharField(
        "publication", max_length=12, choices=PublicationStatus.choices, default=PublicationStatus.DRAFT
    )
    published_at = models.DateTimeField(null=True, blank=True)
    search_vector = SearchVectorField(null=True, editable=False)
    archived_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "produit"
        ordering = ["-created_at"]
        permissions = [
            ("publish_product", "Publier et dépublier un produit"),
            ("archive_product", "Archiver un produit"),
            ("manage_prices", "Fixer les prix de vente et les promotions"),
            ("view_costs", "Voir les coûts et prix d'achat"),
            ("manage_costs", "Saisir les coûts et frais"),
        ]
        constraints = [
            models.UniqueConstraint(fields=["id", "kind"], name="product_id_kind_unique"),
            models.CheckConstraint(condition=models.Q(list_price__gte=0), name="product_price_positive"),
            models.CheckConstraint(condition=models.Q(kind__in=["VEHICLE", "PART"]), name="product_kind"),
            models.CheckConstraint(
                condition=models.Q(status__in=PublicationStatus.values), name="product_status"
            ),
            models.CheckConstraint(
                condition=~models.Q(status="PUBLISHED") | models.Q(published_at__isnull=False),
                name="product_published_has_date",
            ),
        ]
        indexes = [
            GinIndex(fields=["search_vector"], name="product_search_idx"),
            models.Index(fields=["kind", "status"], name="product_kind_status_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.sku} · {self.title}"

    @property
    def is_public(self) -> bool:
        return self.status == PublicationStatus.PUBLISHED


class ProductStatusChange(StatusChangeBase):
    subject = models.ForeignKey(Product, on_delete=models.PROTECT, related_name="status_changes")

    class Meta(StatusChangeBase.Meta):
        verbose_name = "historique de publication"


class SlugHistory(BaseModel):
    """Ancien slug : redirection 301 vers le slug courant (CAT-06)."""

    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="old_slugs")
    slug = models.SlugField(max_length=180, unique=True)

    class Meta:
        verbose_name = "ancien slug"


class ProductImage(BaseModel):
    """Photo ordonnée ; la première est la principale (CAT-04)."""

    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="images")
    file = models.ForeignKey("core.StoredFile", on_delete=models.PROTECT, related_name="+")
    variants = models.JSONField(default=dict, blank=True)
    alt_text = models.CharField("texte alternatif", max_length=200)
    position = models.PositiveSmallIntegerField(default=0)

    class Meta:
        verbose_name = "photo"
        ordering = ["position"]
        constraints = [
            models.UniqueConstraint(
                fields=["product", "position"],
                name="product_image_position_unique",
                deferrable=models.Deferrable.DEFERRED,
            ),
            models.CheckConstraint(condition=~models.Q(alt_text=""), name="product_image_alt_required"),
        ]
