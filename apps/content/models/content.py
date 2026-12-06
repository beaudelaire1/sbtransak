"""Contenus éditoriaux (SPEC §5.16, §6.14)."""

from django.conf import settings
from django.db import models

from apps.core.models.base import BaseModel


class LegalDocument(BaseModel):
    class Kind(models.TextChoices):
        CGV = "CGV", "Conditions générales de vente"
        PRIVACY = "PRIVACY", "Politique de confidentialité"
        LEGAL_NOTICE = "LEGAL_NOTICE", "Mentions légales"
        COOKIES = "COOKIES", "Gestion des cookies"

    kind = models.CharField(max_length=12, choices=Kind.choices, unique=True)

    class Meta:
        verbose_name = "document légal"
        verbose_name_plural = "documents légaux"
        permissions = [("manage_content", "Gérer les contenus, la FAQ, les bannières et les vitrines")]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(kind__in=["CGV", "PRIVACY", "LEGAL_NOTICE", "COOKIES"]),
                name="legal_document_kind",
            )
        ]

    def __str__(self) -> str:
        return self.get_kind_display()


class LegalDocumentVersion(BaseModel):
    """Version d'un document légal. Figée en base dès sa publication (CNT-01)."""

    document = models.ForeignKey(LegalDocument, on_delete=models.PROTECT, related_name="versions")
    version_no = models.PositiveIntegerField()
    body = models.TextField("texte")
    change_summary = models.CharField("résumé des modifications", max_length=300, blank=True)
    effective_from = models.DateField("en vigueur à partir du", null=True, blank=True)
    published_at = models.DateTimeField(null=True, blank=True)
    published_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )

    class Meta:
        verbose_name = "version d'un document légal"
        ordering = ["document", "-version_no"]
        constraints = [
            models.UniqueConstraint(fields=["document", "version_no"], name="legal_version_unique"),
            models.UniqueConstraint(
                fields=["document"], condition=models.Q(published_at__isnull=True), name="legal_single_draft"
            ),
            models.CheckConstraint(condition=models.Q(version_no__gte=1), name="legal_version_positive"),
        ]

    def __str__(self) -> str:
        return f"{self.document} v{self.version_no}"


class FaqEntry(BaseModel):
    class Theme(models.TextChoices):
        VEHICLES = "VEHICLES", "Véhicules"
        PARTS = "PARTS", "Pièces détachées"
        ORDERS = "ORDERS", "Commandes et paiement"
        PICKUP = "PICKUP", "Retrait et livraison"
        WARRANTY = "WARRANTY", "Garanties et retours"
        ACCOUNT = "ACCOUNT", "Compte client"

    theme = models.CharField("thème", max_length=10, choices=Theme.choices)
    question = models.CharField(max_length=200)
    answer = models.TextField("réponse")
    position = models.PositiveIntegerField(default=0)
    is_published = models.BooleanField("publiée", default=True)

    class Meta:
        verbose_name = "question fréquente"
        verbose_name_plural = "questions fréquentes"
        ordering = ["theme", "position", "question"]


class Banner(BaseModel):
    """Bannière avec emplacement et période de diffusion (CNT-02)."""

    class Slot(models.TextChoices):
        HOME_HERO = "HOME_HERO", "Accueil, en tête"
        HOME_STRIP = "HOME_STRIP", "Accueil, bandeau"
        VEHICLES = "VEHICLES", "Catalogue des véhicules"
        PARTS = "PARTS", "Catalogue des pièces"

    slot = models.CharField("emplacement", max_length=10, choices=Slot.choices)
    title = models.CharField("titre", max_length=120)
    text = models.CharField("texte", max_length=240, blank=True)
    image = models.ForeignKey(
        "core.StoredFile", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    link = models.CharField("lien", max_length=300, blank=True)
    starts_at = models.DateTimeField("début")
    ends_at = models.DateTimeField("fin")
    position = models.PositiveIntegerField(default=0)

    class Meta:
        verbose_name = "bannière"
        ordering = ["slot", "position", "-starts_at"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(ends_at__gt=models.F("starts_at")), name="banner_period"
            )
        ]
        indexes = [models.Index(fields=["slot", "starts_at", "ends_at"])]


class Showcase(BaseModel):
    """Vitrine choisie à la main ou calculée (CNT-03)."""

    class Slot(models.TextChoices):
        FEATURED_VEHICLES = "FEATURED_VEHICLES", "Véhicules mis en avant"
        POPULAR_PARTS = "POPULAR_PARTS", "Pièces populaires"

    class Mode(models.TextChoices):
        MANUAL = "MANUAL", "Choix manuel"
        COMPUTED = "COMPUTED", "Calculée"

    slot = models.CharField(max_length=20, choices=Slot.choices, unique=True)
    mode = models.CharField(max_length=8, choices=Mode.choices, default=Mode.COMPUTED)

    class Meta:
        verbose_name = "vitrine"


class ShowcaseItem(BaseModel):
    """Produit d'une vitrine manuelle. Identifiant seul : `content` ne dépend pas du catalogue (§4.2)."""

    showcase = models.ForeignKey(Showcase, on_delete=models.CASCADE, related_name="items")
    product_id = models.UUIDField()
    position = models.PositiveIntegerField(default=0)

    class Meta:
        verbose_name = "élément de vitrine"
        ordering = ["position"]
        constraints = [
            models.UniqueConstraint(fields=["showcase", "product_id"], name="showcase_item_unique")
        ]
