"""Formulaires de la gestion des ventes et de la facturation (lot 3)."""

from __future__ import annotations

from django import forms

from apps.backoffice.forms_catalog import DATE_INPUT
from apps.billing import api as billing
from apps.parties import api as parties
from apps.sales import api as sales

AMOUNT = {"min_value": 0, "decimal_places": 2, "max_digits": 12}


class _Styled(forms.Form):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            if not isinstance(
                field.widget, forms.CheckboxInput | forms.CheckboxSelectMultiple | forms.HiddenInput
            ):
                field.widget.attrs.setdefault("class", "form-control")


# --- Tiers ------------------------------------------------------------------------------------


class CustomerForm(_Styled):
    kind = forms.ChoiceField(label="Type", choices=[("PERSON", "Particulier"), ("ORGANIZATION", "Société")])
    first_name = forms.CharField(label="Prénom", max_length=100, required=False)
    last_name = forms.CharField(label="Nom", max_length=100, required=False)
    company_name = forms.CharField(label="Raison sociale", max_length=160, required=False)
    siret = forms.CharField(label="SIRET", max_length=17, required=False)
    vat_number = forms.CharField(label="N° de TVA intracommunautaire", max_length=20, required=False)
    email = forms.EmailField(label="E-mail", required=False)
    phone = forms.CharField(label="Téléphone", max_length=30, required=False)
    fiscal_residence = forms.ChoiceField(
        label="Résidence fiscale",
        choices=[("FR", "France"), ("OTHER", "Autre pays")],
        help_text="Détermine le plafond des paiements en espèces (BR-41).",
    )
    notes = forms.CharField(label="Notes internes", required=False, widget=forms.Textarea(attrs={"rows": 3}))


class AddressForm(_Styled):
    label = forms.CharField(label="Libellé", max_length=60, required=False)
    line1 = forms.CharField(label="Adresse", max_length=200)
    line2 = forms.CharField(label="Complément", max_length=200, required=False)
    postal_code = forms.CharField(label="Code postal", max_length=10)
    city = forms.CharField(label="Ville", max_length=100)
    country = forms.CharField(label="Pays", max_length=60, initial="France")
    is_default_billing = forms.BooleanField(label="Adresse de facturation par défaut", required=False)
    is_default_delivery = forms.BooleanField(label="Adresse de livraison par défaut", required=False)


class ConsentForm(_Styled):
    channel = forms.ChoiceField(label="Canal", choices=[("EMAIL", "E-mail"), ("SMS", "SMS")])
    granted = forms.TypedChoiceField(
        label="Choix du client",
        choices=[("1", "Accepte"), ("0", "Refuse ou retire")],
        coerce=lambda v: v == "1",
    )
    text = forms.CharField(
        label="Texte présenté au client",
        initial=(
            "J'accepte de recevoir les offres et actualités de SB Transak Guyane. "
            "Désinscription à tout moment."
        ),
        widget=forms.Textarea(attrs={"rows": 2}),
    )


class IdentityForm(_Styled):
    document_type = forms.ChoiceField(label="Justificatif")
    document_number = forms.CharField(label="Numéro", max_length=40)
    issued_by = forms.CharField(label="Autorité de délivrance", max_length=120, required=False)
    issued_at = forms.CharField(label="Date de délivrance", required=False, widget=DATE_INPUT)
    birth_date = forms.CharField(label="Date de naissance", required=False, widget=DATE_INPUT)
    birth_place = forms.CharField(label="Lieu de naissance", max_length=120, required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["document_type"].choices = list(parties.IDENTITY_DOCUMENT_TYPES.items())


# --- Devis et commandes -----------------------------------------------------------------------


class NewDocumentForm(_Styled):
    """Nouveau devis ou nouvelle commande : le client est choisi par sa fiche (recherche)."""

    customer_id = forms.UUIDField(widget=forms.HiddenInput)


class QuoteHeaderForm(_Styled):
    valid_until = forms.DateField(label="Valable jusqu'au", widget=DATE_INPUT)
    terms = forms.CharField(
        label="Conditions particulières", required=False, widget=forms.Textarea(attrs={"rows": 3})
    )


class OrderHeaderForm(_Styled):
    notes = forms.CharField(label="Remarques", required=False, widget=forms.Textarea(attrs={"rows": 3}))


class LineForm(_Styled):
    sku = forms.CharField(label="Référence interne", max_length=40)
    quantity = forms.IntegerField(label="Quantité", min_value=1, initial=1)
    unit_price = forms.DecimalField(
        label="Prix unitaire (€)", required=False, help_text="Vide : prix du catalogue.", **AMOUNT
    )
    discount_kind = forms.ChoiceField(label="Remise", required=False)
    discount_value = forms.DecimalField(label="Valeur de remise", required=False, initial=0, **AMOUNT)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["discount_kind"].choices = sales.choice_sets()["discount_kind"]


class AcceptanceForm(_Styled):
    note = forms.CharField(
        label="Mode d'acceptation", max_length=300, required=False, help_text="Ex. : accord signé en agence."
    )
    proof = forms.FileField(label="Preuve (PDF ou image)", required=False)


# --- Exécutions et retours --------------------------------------------------------------------


class HandOverForm(_Styled):
    recipient_name = forms.CharField(label="Remis à (nom de la personne)", max_length=160)
    override_reason = forms.CharField(
        label="Dérogation de la direction : motif de remise sans paiement complet",
        max_length=300,
        required=False,
    )


class ReturnForm(_Styled):
    reason = forms.ChoiceField(label="Motif")
    comment = forms.CharField(label="Commentaire", required=False, widget=forms.Textarea(attrs={"rows": 2}))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["reason"].choices = sales.choice_sets()["return_reason"]


# --- Facturation ------------------------------------------------------------------------------


class DepositForm(_Styled):
    amount = forms.DecimalField(label="Montant TTC de l'acompte (€)", **AMOUNT)
    label = forms.CharField(label="Libellé", max_length=300, required=False)


class PaymentForm(_Styled):
    amount = forms.DecimalField(label="Montant (€)", **AMOUNT)
    method = forms.ChoiceField(label="Moyen")
    reference = forms.CharField(label="Référence (n° de chèque, virement…)", max_length=120, required=False)
    idempotency_key = forms.CharField(widget=forms.HiddenInput)

    def __init__(self, *args, methods=(), **kwargs):
        super().__init__(*args, **kwargs)
        labels = billing.METHOD_LABELS
        self.fields["method"].choices = [(m, labels.get(m, m)) for m in methods]


class RefundForm(_Styled):
    amount = forms.DecimalField(label="Montant remboursé (€)", **AMOUNT)
    method = forms.ChoiceField(label="Moyen")
    reason = forms.CharField(label="Motif", max_length=300)
    idempotency_key = forms.CharField(widget=forms.HiddenInput)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["method"].choices = billing.choice_sets()["methods"]


class PeriodForm(_Styled):
    start = forms.DateField(label="Du", widget=DATE_INPUT)
    end = forms.DateField(label="Au", widget=DATE_INPUT)

    def clean(self):
        data = super().clean()
        if data.get("start") and data.get("end") and data["start"] > data["end"]:
            self.add_error("end", "La fin suit le début.")
        return data
