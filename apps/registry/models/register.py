"""Registre des objets mobiliers (SPEC §5.9, §6.10, BR-60, BR-61).

`RegisterEntry` est en ajout seul (trigger). L'identité du vendeur est figée et chiffrée (REG-06).
`RegisterAccess` trace chaque consultation (REG-05) ; il n'est jamais modifié et purgé après un an.
"""

from django.conf import settings
from django.db import models

from apps.core.models.base import BaseModel
from apps.core.money import amount_field


class PaymentMethod(models.TextChoices):
    TRANSFER = "TRANSFER", "Virement"
    CHECK = "CHECK", "Chèque"
    CASH = "CASH", "Espèces"
    CARD = "CARD", "Carte bancaire"
    TRADE_IN = "TRADE_IN", "Reprise (déduite d'une vente)"
    OTHER = "OTHER", "Autre"


class RegisterEntry(BaseModel):
    class Source(models.TextChoices):
        RECEIPT = "RECEIPT", "Réception fournisseur"
        DIRECT_PURCHASE = "DIRECT_PURCHASE", "Achat direct"
        CUSTOMER_RETURN = "CUSTOMER_RETURN", "Retour client"
        RECTIFICATION = "RECTIFICATION", "Rectification"

    number = models.PositiveIntegerField("numéro d'ordre", unique=True)
    recorded_at = models.DateTimeField("date d'inscription")
    acquired_at = models.DateField("date d'acquisition")
    product = models.ForeignKey("catalog.Product", on_delete=models.PROTECT, related_name="+")
    description = models.CharField(max_length=300)
    identification = models.CharField("identification (VIN, n° de série, référence)", max_length=120)
    seller = models.ForeignKey("parties.Party", on_delete=models.PROTECT, related_name="+")
    seller_name = models.CharField("vendeur (nom affiché)", max_length=200)
    seller_identity = models.TextField("identité du vendeur (chiffrée)")
    price = amount_field(verbose_name="prix d'achat")
    payment_method = models.CharField(max_length=10, choices=PaymentMethod.choices)
    source = models.CharField(max_length=16, choices=Source.choices)
    source_reference = models.CharField(max_length=60, blank=True)
    rectifies = models.ForeignKey(
        "self", on_delete=models.PROTECT, null=True, blank=True, related_name="rectifications"
    )
    rectification_reason = models.CharField(max_length=300, blank=True)
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )

    class Meta:
        verbose_name = "inscription au registre"
        verbose_name_plural = "registre des objets mobiliers"
        ordering = ["-number"]
        permissions = [
            ("record_entry", "Saisir au registre (achats directs, rectifications)"),
            ("view_register", "Consulter et exporter le registre"),
        ]
        constraints = [
            models.CheckConstraint(condition=models.Q(price__gte=0), name="register_price_positive"),
            models.CheckConstraint(
                condition=models.Q(payment_method__in=PaymentMethod.values), name="register_payment_method"
            ),
            models.CheckConstraint(
                condition=models.Q(
                    source__in=["RECEIPT", "DIRECT_PURCHASE", "CUSTOMER_RETURN", "RECTIFICATION"]
                ),
                name="register_source",
            ),
            models.CheckConstraint(
                condition=~models.Q(source="RECTIFICATION")
                | (models.Q(rectifies__isnull=False) & ~models.Q(rectification_reason="")),
                name="register_rectification_linked",
            ),
        ]
        indexes = [models.Index(fields=["recorded_at"])]

    def __str__(self) -> str:
        return f"n° {self.number} · {self.description}"


class RegisterAccess(BaseModel):
    class Action(models.TextChoices):
        LIST = "LIST", "Consultation de la liste"
        VIEW = "VIEW", "Consultation d'une inscription"
        EXPORT = "EXPORT", "Export PDF"

    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    action = models.CharField(max_length=8, choices=Action.choices)
    entry = models.ForeignKey(
        RegisterEntry, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    period_start = models.DateField(null=True, blank=True)
    period_end = models.DateField(null=True, blank=True)
    query = models.CharField(max_length=120, blank=True)
    reason = models.CharField("motif", max_length=300)
    ip = models.GenericIPAddressField(null=True, blank=True)

    class Meta:
        verbose_name = "consultation du registre"
        ordering = ["-created_at"]
        constraints = [
            models.CheckConstraint(condition=~models.Q(reason=""), name="register_access_has_reason"),
            models.CheckConstraint(
                condition=models.Q(action__in=["LIST", "VIEW", "EXPORT"]), name="register_access_action"
            ),
        ]
