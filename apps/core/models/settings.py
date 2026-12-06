from django.contrib.postgres.fields import ArrayField
from django.db import models

from .base import VersionedModel


def default_business_days() -> list[int]:
    return [0, 1, 2, 3, 4, 5]  # lundi à samedi


class BusinessSettings(VersionedModel):
    """Paramètres métier typés (ARCHITECTURE.md §5.15). Une seule ligne.

    Modifiables par DIRECTION et SUPER_ADMIN, chaque modification est auditée.
    Les valeurs vides restent vides tant que le client ne les a pas validées.
    """

    singleton = models.BooleanField(default=True, unique=True, editable=False)
    trade_name = models.CharField("nom commercial", max_length=120, default="SB Transak Guyane")
    legal_name = models.CharField("raison sociale", max_length=160, blank=True)
    tagline = models.CharField("slogan", max_length=160, default="Votre transport, notre priorité")
    siret = models.CharField("SIRET", max_length=14, blank=True)
    vat_number = models.CharField("n° de TVA", max_length=20, blank=True)
    address_line = models.CharField("adresse", max_length=200, blank=True)
    postal_code = models.CharField("code postal", max_length=10, blank=True)
    city = models.CharField("ville", max_length=100, blank=True)
    area = models.CharField("zone desservie", max_length=120, default="Guyane française")
    phones = ArrayField(models.CharField(max_length=20), default=list, blank=True, verbose_name="téléphones")
    public_email = models.EmailField("e-mail public", blank=True)
    inquiry_recipients = ArrayField(
        models.EmailField(), default=list, blank=True, verbose_name="destinataires des demandes"
    )
    opening_hours = models.TextField("horaires", blank=True)
    # Paramètres de fonctionnement (lot 1). Valeurs par défaut de la SPEC, modifiables par la direction.
    business_hours_start = models.PositiveSmallIntegerField("ouverture (heure)", default=8)
    business_hours_end = models.PositiveSmallIntegerField("fermeture (heure)", default=18)
    business_days = ArrayField(
        models.PositiveSmallIntegerField(),
        default=default_business_days,
        blank=True,
        verbose_name="jours ouvrés (0 = lundi)",
    )
    inquiry_escalation_hours = models.PositiveSmallIntegerField(
        "délai de traitement d'une demande (heures ouvrées)", default=4
    )
    inquiry_auto_assign = models.BooleanField(
        "attribution automatique des demandes (tourniquet)", default=False
    )
    sold_vehicle_visible_days = models.PositiveSmallIntegerField(
        "durée d'affichage d'un véhicule vendu (jours)", default=15
    )
    # Ventes et facturation (lot 3). Valeurs par défaut du §4 et du §8.5, à confirmer par l'entreprise.
    quote_validity_days = models.PositiveSmallIntegerField("validité d'un devis (jours)", default=30)
    online_allocation_hours = models.PositiveSmallIntegerField(
        "durée d'une allocation en ligne (heures, D-02)", default=48
    )
    max_discount_percent = models.DecimalField(
        "plafond de remise sans dérogation (%)", max_digits=5, decimal_places=2, default=10
    )
    payment_methods = ArrayField(
        models.CharField(max_length=10),
        default=list,
        blank=True,
        verbose_name="moyens de paiement acceptés sur place (D-05)",
    )
    cash_limit_resident = models.DecimalField(
        "plafond espèces, résident fiscal français (€)", max_digits=12, decimal_places=2, default=1000
    )
    cash_limit_non_resident = models.DecimalField(
        "plafond espèces, non-résident (€)", max_digits=12, decimal_places=2, default=10000
    )
    invoice_prefix = models.CharField("préfixe des factures (D-12)", max_length=10, blank=True)
    deposit_prefix = models.CharField("préfixe des factures d'acompte", max_length=10, blank=True)
    credit_note_prefix = models.CharField("préfixe des avoirs", max_length=10, blank=True)
    payment_terms = models.CharField(
        "conditions de paiement (mention de facture)",
        max_length=300,
        default="Paiement à réception de facture.",
    )
    payment_due_days = models.PositiveSmallIntegerField("échéance de paiement (jours)", default=0)
    late_penalty_text = models.TextField(
        "pénalités de retard (clients professionnels)",
        default=(
            "En cas de retard de paiement : pénalités au taux de trois fois le taux d'intérêt légal et "
            "indemnité forfaitaire pour frais de recouvrement de 40 € (art. L441-10 du Code de commerce)."
        ),
    )
    tax_exemption_text = models.CharField(
        "mention d'exonération de TVA (D-11)",
        max_length=300,
        default="TVA non applicable, art. 294 du CGI.",
    )
    legal_guarantee_text = models.TextField(
        "rappel de la garantie légale (factures aux particuliers)",
        default=(
            "Garantie légale de conformité : 2 ans à compter de la délivrance (art. L217-3 et suivants du "
            "Code de la consommation) ; pour un bien d'occasion, le défaut est présumé antérieur "
            "pendant 12 mois. "
            "Garantie des vices cachés (art. 1641 et suivants du Code civil)."
        ),
    )

    class Meta:
        verbose_name = "paramètres métier"
        verbose_name_plural = "paramètres métier"
        permissions = [("manage_settings", "Modifier les paramètres métier")]
        constraints = [
            models.CheckConstraint(condition=models.Q(singleton=True), name="business_settings_singleton"),
            models.CheckConstraint(
                condition=models.Q(siret="") | models.Q(siret__regex=r"^[0-9]{14}$"),
                name="business_settings_siret_format",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    business_hours_start__lt=models.F("business_hours_end"), business_hours_end__lte=24
                ),
                name="business_settings_hours",
            ),
            models.CheckConstraint(
                condition=models.Q(max_discount_percent__gte=0, max_discount_percent__lte=100),
                name="business_settings_discount",
            ),
        ]

    def __str__(self) -> str:
        return self.trade_name
