from django.conf import settings
from django.db import models
from django.db.models.functions import Lower

from apps.core.models.base import BaseModel, VersionedModel


class Party(VersionedModel):
    """Tiers : personne ou société (SPEC §6.3, ADR-008).

    Lot 0 : la fiche minimale utilisée par les demandes entrantes. `Customer`,
    `Address`, `Consent` et `IdentityRecord` arrivent au lot 1.
    """

    class Kind(models.TextChoices):
        PERSON = "PERSON", "Personne"
        ORGANIZATION = "ORGANIZATION", "Société"

    class FiscalResidence(models.TextChoices):
        FR = "FR", "France"
        OTHER = "OTHER", "Autre"

    kind = models.CharField(max_length=12, choices=Kind.choices, default=Kind.PERSON)
    first_name = models.CharField("prénom", max_length=100, blank=True)
    last_name = models.CharField("nom", max_length=100, blank=True)
    company_name = models.CharField("raison sociale", max_length=160, blank=True)
    siret = models.CharField(max_length=14, null=True, blank=True)
    vat_number = models.CharField(max_length=20, blank=True)
    email = models.EmailField(blank=True)
    phone = models.CharField("téléphone (E.164)", max_length=16, blank=True)
    fiscal_residence = models.CharField(
        max_length=5, choices=FiscalResidence.choices, default=FiscalResidence.FR
    )
    fiscal_residence_declared_at = models.DateTimeField(null=True, blank=True)
    notes = models.TextField(blank=True)
    archived_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "tiers"
        verbose_name_plural = "tiers"
        permissions = [
            ("view_customers", "Consulter les clients et tiers"),
            ("manage_customers", "Créer et modifier les clients"),
            ("merge_parties", "Fusionner des doublons"),
        ]
        indexes = [models.Index(Lower("email"), name="party_email_ci_idx"), models.Index(fields=["phone"])]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(kind__in=["PERSON", "ORGANIZATION"]), name="party_kind"
            ),
            models.CheckConstraint(
                condition=~models.Q(kind="ORGANIZATION") | ~models.Q(company_name=""),
                name="party_organization_has_company_name",
            ),
            models.CheckConstraint(
                condition=models.Q(siret__isnull=True) | models.Q(siret__regex=r"^[0-9]{14}$"),
                name="party_siret_format",
            ),
            models.UniqueConstraint(
                fields=["siret"], condition=models.Q(siret__isnull=False), name="party_siret_unique"
            ),
            models.CheckConstraint(
                condition=models.Q(phone="") | models.Q(phone__regex=r"^\+[1-9][0-9]{7,14}$"),
                name="party_phone_e164",
            ),
        ]

    def __str__(self) -> str:
        return self.display_name

    @property
    def display_name(self) -> str:
        if self.kind == self.Kind.ORGANIZATION:
            return self.company_name
        return f"{self.first_name} {self.last_name}".strip() or self.email or self.phone


class Address(BaseModel):
    """Adresse d'un tiers (PTY-04). Une adresse de facturation et une de livraison par défaut au plus."""

    party = models.ForeignKey(Party, on_delete=models.CASCADE, related_name="addresses")
    label = models.CharField("libellé", max_length=60, blank=True)
    line1 = models.CharField("adresse", max_length=200)
    line2 = models.CharField("complément", max_length=200, blank=True)
    postal_code = models.CharField("code postal", max_length=10)
    city = models.CharField("ville", max_length=100)
    country = models.CharField("pays", max_length=60, default="France")
    is_default_billing = models.BooleanField("facturation par défaut", default=False)
    is_default_delivery = models.BooleanField("livraison par défaut", default=False)

    class Meta:
        verbose_name = "adresse"
        ordering = ["-is_default_billing", "created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["party"],
                condition=models.Q(is_default_billing=True),
                name="address_one_default_billing",
            ),
            models.UniqueConstraint(
                fields=["party"],
                condition=models.Q(is_default_delivery=True),
                name="address_one_default_delivery",
            ),
        ]

    def as_lines(self) -> list[str]:
        return [
            p for p in (self.line1, self.line2, f"{self.postal_code} {self.city}".strip(), self.country) if p
        ]


class Consent(BaseModel):
    """Consentement à la prospection (PTY-06). Ajout seul : un retrait est un nouvel enregistrement."""

    class Channel(models.TextChoices):
        EMAIL = "EMAIL", "E-mail"
        SMS = "SMS", "SMS"
        ALERT = "ALERT", "Alertes sur les favoris"

    party = models.ForeignKey(Party, on_delete=models.CASCADE, related_name="consents")
    channel = models.CharField(max_length=5, choices=Channel.choices)
    granted = models.BooleanField()
    text = models.TextField("texte présenté")
    source = models.CharField("recueilli via", max_length=60)
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )

    class Meta:
        verbose_name = "consentement"
        ordering = ["-created_at"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(channel__in=["EMAIL", "SMS", "ALERT"]), name="consent_channel"
            )
        ]


class IdentityRecord(BaseModel):
    """Justificatif d'identité présenté (PTY-07). Données chiffrées ; seul le type est en clair."""

    party = models.ForeignKey(Party, on_delete=models.CASCADE, related_name="identity_records")
    document_type = models.CharField(max_length=20)
    payload = models.TextField("données chiffrées")
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )

    class Meta:
        verbose_name = "justificatif d'identité"
        ordering = ["-created_at"]


class CustomerAccount(BaseModel):
    """Rattachement d'un compte web à son client (SPEC §6.3 `Customer.user`, PTY-02).

    Un client existe sans compte (PTY-01) ; un compte web correspond à un seul client.
    """

    party = models.OneToOneField(Party, on_delete=models.PROTECT, related_name="web_account")
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    attached_by = models.CharField("rattachement", max_length=12)  # EMAIL_MATCH ou CREATED

    class Meta:
        verbose_name = "compte client web"
        verbose_name_plural = "comptes clients web"
        constraints = [
            models.CheckConstraint(
                condition=models.Q(attached_by__in=["EMAIL_MATCH", "CREATED"]),
                name="customer_account_attached_by",
            )
        ]
