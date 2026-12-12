from django import forms
from django.contrib.postgres.forms import SimpleArrayField

from apps.parties.api import normalize_phone


class GateDecisionForm(forms.Form):
    decision = forms.CharField(
        label="Décision retenue",
        max_length=4000,
        widget=forms.Textarea(attrs={"rows": 3, "class": "form-control"}),
    )
    version = forms.IntegerField(widget=forms.HiddenInput)


class TaxRatesForm(forms.Form):
    """Taux de TVA (enregistrés dans les paramètres de D-11). L'exonéré reste à 0 et n'est pas saisi."""

    standard = forms.DecimalField(
        label="Taux normal (%)", min_value=0, max_value=100, max_digits=5, decimal_places=2
    )
    reduced = forms.DecimalField(
        label="Taux réduit (%)", min_value=0, max_value=100, max_digits=5, decimal_places=2
    )
    version = forms.IntegerField(widget=forms.HiddenInput)


class BusinessSettingsForm(forms.Form):
    trade_name = forms.CharField(label="Nom commercial", max_length=120)
    legal_name = forms.CharField(label="Raison sociale", max_length=160, required=False)
    tagline = forms.CharField(label="Slogan", max_length=160)
    siret = forms.RegexField(
        label="SIRET",
        regex=r"^\d{14}$",
        required=False,
        error_messages={"invalid": "14 chiffres, sans espace."},
    )
    vat_number = forms.CharField(label="N° de TVA", max_length=20, required=False)
    address_line = forms.CharField(label="Adresse", max_length=200, required=False)
    postal_code = forms.CharField(label="Code postal", max_length=10, required=False)
    city = forms.CharField(label="Ville", max_length=100, required=False)
    area = forms.CharField(label="Zone desservie", max_length=120)
    phones = SimpleArrayField(
        forms.CharField(max_length=30),
        label="Téléphones publics",
        required=False,
        help_text="Séparés par des virgules.",
    )
    public_email = forms.EmailField(label="E-mail public", required=False)
    inquiry_recipients = SimpleArrayField(
        forms.EmailField(),
        label="Destinataires des demandes",
        required=False,
        help_text="Séparés par des virgules.",
    )
    opening_hours = forms.CharField(
        label="Horaires", required=False, widget=forms.Textarea(attrs={"rows": 3})
    )
    business_hours_start = forms.IntegerField(label="Ouverture (heure)", min_value=0, max_value=23)
    business_hours_end = forms.IntegerField(label="Fermeture (heure)", min_value=1, max_value=24)
    business_days = forms.TypedMultipleChoiceField(
        label="Jours ouvrés",
        coerce=int,
        required=False,
        choices=[
            (0, "Lundi"),
            (1, "Mardi"),
            (2, "Mercredi"),
            (3, "Jeudi"),
            (4, "Vendredi"),
            (5, "Samedi"),
            (6, "Dimanche"),
        ],
        widget=forms.CheckboxSelectMultiple,
    )
    inquiry_escalation_hours = forms.IntegerField(
        label="Délai de traitement d'une demande (heures ouvrées)",
        min_value=1,
        max_value=72,
        help_text="Au-delà, la demande remonte au responsable commercial (CRM-04).",
    )
    inquiry_auto_assign = forms.BooleanField(
        label="Attribuer automatiquement les demandes aux commerciaux (tourniquet)", required=False
    )
    sold_vehicle_visible_days = forms.IntegerField(
        label="Affichage d'un véhicule vendu (jours)",
        min_value=0,
        max_value=90,
        help_text="Puis il est dépublié automatiquement (VEH-07).",
    )
    quote_validity_days = forms.IntegerField(label="Validité d'un devis (jours)", min_value=1, max_value=180)
    online_allocation_hours = forms.IntegerField(
        label="Réservation du stock d'une commande en ligne (heures, D-02)",
        min_value=1,
        max_value=336,
        help_text="Passé ce délai sans confirmation, le stock est libéré.",
    )
    max_discount_percent = forms.DecimalField(
        label="Plafond de remise sans dérogation (%)",
        min_value=0,
        max_value=100,
        decimal_places=2,
        help_text="Au-delà, la permission « remise au-delà du plafond » est requise (BR-05).",
    )
    payment_methods = forms.MultipleChoiceField(
        label="Moyens de paiement acceptés sur place (D-05)",
        required=False,
        choices=[
            ("CASH", "Espèces"),
            ("CARD", "Carte"),
            ("TRANSFER", "Virement"),
            ("CHEQUE", "Chèque"),
            ("OTHER", "Autre"),
        ],
        widget=forms.CheckboxSelectMultiple,
        help_text="Aucun encaissement n'est possible tant qu'aucun moyen n'est coché.",
    )
    cash_limit_resident = forms.DecimalField(
        label="Plafond espèces, résident fiscal français (€)", min_value=0
    )
    cash_limit_non_resident = forms.DecimalField(label="Plafond espèces, non-résident (€)", min_value=0)
    invoice_prefix = forms.RegexField(
        label="Préfixe des factures",
        regex=r"^[A-Z0-9]{0,10}$",
        required=False,
        help_text="Ex. FAC → FAC-2026-00001. Obligatoire pour émettre une facture.",
    )
    deposit_prefix = forms.RegexField(
        label="Préfixe des factures d'acompte",
        regex=r"^[A-Z0-9]{0,10}$",
        required=False,
        help_text="Série distincte des factures, ex. FACAC.",
    )
    credit_note_prefix = forms.RegexField(
        label="Préfixe des avoirs",
        regex=r"^[A-Z0-9]{0,10}$",
        required=False,
        help_text="Ex. AV → AV-2026-00001.",
    )
    payment_terms = forms.CharField(label="Conditions de paiement (facture)", max_length=300)
    payment_due_days = forms.IntegerField(label="Échéance de paiement (jours)", min_value=0, max_value=90)
    tax_exemption_text = forms.CharField(label="Mention d'exonération de TVA", max_length=300)
    late_penalty_text = forms.CharField(
        label="Pénalités de retard (clients professionnels)", widget=forms.Textarea(attrs={"rows": 3})
    )
    legal_guarantee_text = forms.CharField(
        label="Rappel de la garantie légale (particuliers)", widget=forms.Textarea(attrs={"rows": 3})
    )

    version = forms.IntegerField(widget=forms.HiddenInput)

    def clean(self):
        data = super().clean()
        start, end = data.get("business_hours_start"), data.get("business_hours_end")
        if start is not None and end is not None and start >= end:
            self.add_error("business_hours_end", "La fermeture suit l'ouverture.")
        prefixes = [
            data.get(k) for k in ("invoice_prefix", "deposit_prefix", "credit_note_prefix") if data.get(k)
        ]
        if len(prefixes) != len(set(prefixes)):
            self.add_error("credit_note_prefix", "Chaque type de document a son propre préfixe (BR-50).")
        return data

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name, field in self.fields.items():
            if name not in ("version", "business_days", "inquiry_auto_assign", "payment_methods"):
                field.widget.attrs.setdefault("class", "form-control")

    def clean_phones(self) -> list[str]:
        cleaned = []
        for raw in self.cleaned_data["phones"]:
            try:
                normalize_phone(raw)
            except ValueError as exc:
                raise forms.ValidationError(f"Numéro invalide : {raw}") from exc
            cleaned.append(raw.strip())
        return cleaned


ROLE_CHOICES = [
    ("SUPER_ADMIN", "Super administrateur"),
    ("DIRECTION", "Direction"),
    ("RESPONSABLE_COMMERCIAL", "Responsable commercial"),
    ("COMMERCIAL", "Commercial"),
    ("GESTIONNAIRE_STOCK", "Gestionnaire de stock"),
    ("GESTIONNAIRE_CATALOGUE", "Gestionnaire de catalogue"),
    ("COMPTABILITE", "Comptabilité"),
    ("PREPARATEUR", "Préparateur"),
]


class _Styled(forms.Form):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            if not isinstance(field.widget, forms.CheckboxSelectMultiple | forms.HiddenInput):
                field.widget.attrs.setdefault("class", "form-control")


class StaffInviteForm(_Styled):
    first_name = forms.CharField(label="Prénom", max_length=150)
    last_name = forms.CharField(label="Nom", max_length=150)
    email = forms.EmailField(label="E-mail professionnel")
    employee_reference = forms.RegexField(
        label="Matricule",
        regex=r"^[A-Za-z0-9-]{2,30}$",
        error_messages={"invalid": "Lettres, chiffres et tirets (2 à 30)."},
    )
    department = forms.CharField(label="Service", max_length=80, required=False)
    roles = forms.MultipleChoiceField(
        label="Rôles", choices=ROLE_CHOICES, widget=forms.CheckboxSelectMultiple
    )


class StaffRolesForm(_Styled):
    department = forms.CharField(label="Service", max_length=80, required=False)
    roles = forms.MultipleChoiceField(
        label="Rôles", choices=ROLE_CHOICES, widget=forms.CheckboxSelectMultiple
    )


class AuditFilterForm(_Styled):
    q = forms.CharField(
        label="Recherche",
        required=False,
        max_length=100,
        widget=forms.TextInput(attrs={"placeholder": "Action, objet, requête…", "type": "search"}),
    )
    actor = forms.CharField(label="Acteur (e-mail)", required=False, max_length=254)
    since = forms.DateField(label="Depuis le", required=False, widget=forms.DateInput(attrs={"type": "date"}))
    until = forms.DateField(label="Jusqu'au", required=False, widget=forms.DateInput(attrs={"type": "date"}))
