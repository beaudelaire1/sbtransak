"""Formulaires de l'espace client (SPEC §5.14)."""

from __future__ import annotations

from django import forms

ALERT_TEXT = (
    "Je souhaite être prévenu par e-mail des baisses de prix sur mes favoris. "
    "Désactivable à tout moment depuis mon profil."
)
MARKETING_TEXT = (
    "J'accepte de recevoir les offres et actualités de SB Transak Guyane par e-mail. "
    "Désinscription à tout moment."
)


class _Styled(forms.Form):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            if not isinstance(field.widget, forms.CheckboxInput | forms.HiddenInput):
                field.widget.attrs.setdefault("class", "form-control")


class ProfileForm(_Styled):
    first_name = forms.CharField(label="Prénom", max_length=100, required=False)
    last_name = forms.CharField(label="Nom", max_length=100)
    company_name = forms.CharField(label="Raison sociale", max_length=160, required=False)
    phone = forms.CharField(label="Téléphone", max_length=30, required=False, help_text="Ex. 0694 12 34 56")
    fiscal_residence = forms.ChoiceField(
        label="Résidence fiscale",
        choices=[("FR", "France (Guyane comprise)"), ("OTHER", "Autre pays")],
        help_text="Détermine le plafond légal des paiements en espèces.",
    )
    version = forms.IntegerField(widget=forms.HiddenInput)

    def __init__(self, *args, professional: bool = False, **kwargs):
        super().__init__(*args, **kwargs)
        if not professional:
            del self.fields["company_name"]


class AlertsForm(forms.Form):
    price_alerts = forms.BooleanField(label=ALERT_TEXT, required=False)
    marketing = forms.BooleanField(label=MARKETING_TEXT, required=False)


class AddressForm(_Styled):
    label = forms.CharField(label="Libellé", max_length=60, required=False, help_text="Ex. Domicile, Bureau")
    line1 = forms.CharField(label="Adresse", max_length=200)
    line2 = forms.CharField(label="Complément", max_length=200, required=False)
    postal_code = forms.CharField(label="Code postal", max_length=10)
    city = forms.CharField(label="Ville", max_length=100)
    country = forms.CharField(label="Pays", max_length=60, initial="France")
    is_default_billing = forms.BooleanField(label="Adresse de facturation par défaut", required=False)
    is_default_delivery = forms.BooleanField(label="Adresse de livraison par défaut", required=False)


class CloseAccountForm(_Styled):
    confirm_email = forms.EmailField(label="Pour confirmer, saisissez l'e-mail de votre compte")
