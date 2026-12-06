"""Formulaires de la gestion des achats et du registre (lot 2)."""

from __future__ import annotations

from django import forms

from apps.backoffice.forms_catalog import DATE_INPUT, category_choices
from apps.parts import api as parts
from apps.procurement import api as procurement
from apps.registry import api as registry

MONEY = {"min_value": 0, "decimal_places": 4, "max_digits": 14}


def _choices(key: str):
    return procurement.choice_sets()[key]


def supplier_choices(active_only: bool = True) -> list[tuple[str, str]]:
    return [(str(s.id), s.name) for s in procurement.suppliers(active_only=active_only)]


class SupplierForm(forms.Form):
    company_name = forms.CharField(label="Raison sociale", max_length=160)
    siret = forms.CharField(label="SIRET", max_length=17, required=False)
    email = forms.EmailField(label="E-mail", required=False)
    phone = forms.CharField(label="Téléphone", max_length=30, required=False)
    address = forms.CharField(label="Adresse", max_length=300, required=False)
    supplier_type = forms.ChoiceField(label="Type")
    currency = forms.ChoiceField(label="Devise", initial="EUR")
    payment_terms_days = forms.IntegerField(
        label="Délai de paiement (jours)", min_value=0, max_value=365, initial=30
    )
    usual_lead_time_days = forms.IntegerField(
        label="Délai de livraison habituel (jours)", min_value=0, max_value=365, required=False
    )
    is_active = forms.BooleanField(label="Actif", required=False, initial=True)
    notes = forms.CharField(label="Notes", required=False, widget=forms.Textarea(attrs={"rows": 3}))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["supplier_type"].choices = _choices("supplier_type")
        self.fields["currency"].choices = _choices("currency")


class OfferForm(forms.Form):
    sku = forms.CharField(label="Notre référence interne", max_length=40)
    supplier_reference = forms.CharField(label="Référence fournisseur", max_length=60)
    purchase_price = forms.DecimalField(label="Prix d'achat", **MONEY)
    currency = forms.ChoiceField(label="Devise")
    lead_time_days = forms.IntegerField(label="Délai (jours)", min_value=0, required=False)
    availability = forms.ChoiceField(label="Disponibilité")
    checked_at = forms.DateField(label="Vérifiée le", required=False, widget=DATE_INPUT)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["currency"].choices = _choices("currency")
        self.fields["availability"].choices = _choices("availability")


class NewOrderForm(forms.Form):
    supplier_id = forms.ChoiceField(label="Fournisseur")
    expected_at = forms.DateField(label="Livraison souhaitée", required=False, widget=DATE_INPUT)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["supplier_id"].choices = supplier_choices()


class OrderHeaderForm(forms.Form):
    expected_at = forms.DateField(label="Livraison souhaitée", required=False, widget=DATE_INPUT)
    notes = forms.CharField(
        label="Remarques (imprimées sur le bon)", required=False, widget=forms.Textarea(attrs={"rows": 3})
    )


class OrderLineForm(forms.Form):
    sku = forms.CharField(label="Référence interne", max_length=40)
    quantity = forms.IntegerField(label="Quantité", min_value=1)
    unit_price = forms.DecimalField(label="Prix unitaire", **MONEY)


class NewReceiptForm(forms.Form):
    supplier_id = forms.ChoiceField(label="Fournisseur")
    exchange_rate = forms.DecimalField(
        label="Taux de change (1 devise = x €)",
        min_value=0,
        decimal_places=6,
        max_digits=12,
        required=False,
        help_text="Obligatoire hors euro (PRC-05).",
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["supplier_id"].choices = supplier_choices()


class ReceiptHeaderForm(forms.Form):
    received_at = forms.DateField(label="Reçue le", widget=DATE_INPUT)
    exchange_rate = forms.DecimalField(
        label="Taux de change (1 devise = x €)", min_value=0, decimal_places=6, max_digits=12, required=False
    )
    supplier_document = forms.CharField(
        label="Bon de livraison ou facture fournisseur", max_length=60, required=False
    )
    payment_method = forms.ChoiceField(label="Mode de règlement (registre)")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["payment_method"].choices = _choices("payment")


class ReceiptLineForm(forms.Form):
    sku = forms.CharField(label="Référence interne", max_length=40)
    quantity = forms.IntegerField(label="Quantité reçue", min_value=1)
    unit_price = forms.DecimalField(label="Prix unitaire (devise)", **MONEY)
    identification = forms.CharField(label="VIN ou n° de série (occasion)", max_length=60, required=False)


class LandedCostForm(forms.Form):
    kind = forms.ChoiceField(label="Nature")
    amount = forms.DecimalField(label="Montant (€)", min_value=0, decimal_places=2, max_digits=12)
    allocation_method = forms.ChoiceField(label="Répartition")
    label = forms.CharField(label="Libellé", max_length=120, required=False)
    document = forms.FileField(label="Justificatif (PDF ou image)", required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["kind"].choices = _choices("landed_kind")
        self.fields["allocation_method"].choices = _choices("landed_method")


class DirectPurchaseForm(forms.Form):
    """Achat direct (PRC-08) : fiche existante ou nouvelle pièce, vendeur et son identité."""

    kind = forms.ChoiceField(label="Type d'achat")
    product_mode = forms.ChoiceField(
        label="Bien acheté",
        choices=[("NEW_PART", "Nouvelle pièce"), ("EXISTING", "Fiche existante (véhicule ou pièce)")],
        widget=forms.RadioSelect,
        initial="NEW_PART",
    )
    sku = forms.CharField(label="Référence interne de la fiche existante", max_length=40, required=False)
    title = forms.CharField(label="Désignation de la pièce", max_length=200, required=False)
    category_id = forms.ChoiceField(label="Catégorie de la pièce", required=False)
    condition = forms.ChoiceField(label="État de la pièce", required=False)
    condition_grade = forms.ChoiceField(label="Grade", required=False)
    list_price = forms.DecimalField(
        label="Prix de vente envisagé (€)", min_value=0, decimal_places=2, max_digits=12, required=False
    )
    identification = forms.CharField(
        label="VIN, n° de série ou référence du bien", max_length=60, required=False
    )
    price = forms.DecimalField(label="Prix d'achat (€)", min_value=0, decimal_places=2, max_digits=12)
    payment_method = forms.ChoiceField(label="Mode de règlement")
    purchased_at = forms.DateField(label="Date d'achat", required=False, widget=DATE_INPUT)
    seller_kind = forms.ChoiceField(
        label="Vendeur",
        choices=[("PERSON", "Particulier"), ("ORGANIZATION", "Société")],
        widget=forms.RadioSelect,
        initial="PERSON",
    )
    first_name = forms.CharField(label="Prénom", max_length=100, required=False)
    last_name = forms.CharField(label="Nom", max_length=100, required=False)
    company_name = forms.CharField(label="Raison sociale", max_length=160, required=False)
    siret = forms.CharField(label="SIRET", max_length=17, required=False)
    email = forms.EmailField(label="E-mail", required=False)
    phone = forms.CharField(label="Téléphone", max_length=30, required=False)
    address = forms.CharField(label="Adresse complète", max_length=300)
    birth_date = forms.DateField(label="Date de naissance", required=False, widget=DATE_INPUT)
    birth_place = forms.CharField(label="Lieu de naissance", max_length=120, required=False)
    document_type = forms.ChoiceField(label="Pièce d'identité", required=False)
    document_number = forms.CharField(label="Numéro de la pièce", max_length=40, required=False)
    document_issued_at = forms.DateField(label="Délivrée le", required=False, widget=DATE_INPUT)
    document_issued_by = forms.CharField(label="Délivrée par", max_length=120, required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["kind"].choices = _choices("direct_kind")
        self.fields["payment_method"].choices = _choices("payment")
        self.fields["category_id"].choices = [("", "—"), *category_choices("PART")]
        sets = parts.choice_sets()
        self.fields["condition"].choices = [c for c in sets["condition"] if c[0] != "NEW"]
        self.fields["condition_grade"].choices = [("", "—"), *sets["grade"]]
        self.fields["document_type"].choices = [("", "—"), *registry.DOCUMENT_TYPES.items()]

    def clean(self):
        d = super().clean()
        if d.get("product_mode") == "EXISTING" and not d.get("sku"):
            self.add_error("sku", "Indiquez la référence interne de la fiche.")
        if d.get("product_mode") == "NEW_PART":
            for name in ("title", "category_id", "condition"):
                if not d.get(name):
                    self.add_error(name, "Obligatoire pour une nouvelle pièce.")
        if d.get("seller_kind") == "ORGANIZATION" and not d.get("company_name"):
            self.add_error("company_name", "Obligatoire pour une société.")
        if d.get("seller_kind") == "PERSON":
            for name in ("first_name", "last_name", "document_type", "document_number"):
                if not d.get(name):
                    self.add_error(name, "Obligatoire pour un particulier (registre).")
        return d

    def seller(self) -> dict:
        d = self.cleaned_data
        keys = (
            "first_name",
            "last_name",
            "company_name",
            "siret",
            "email",
            "phone",
            "address",
            "birth_place",
            "document_type",
            "document_number",
            "document_issued_by",
        )
        out = {k: d.get(k) or "" for k in keys}
        out["kind"] = d["seller_kind"]
        out["birth_date"] = d.get("birth_date") or ""
        out["document_issued_at"] = d.get("document_issued_at") or ""
        return out


class RegisterQueryForm(forms.Form):
    reason = forms.CharField(
        label="Motif de la consultation",
        max_length=300,
        help_text="Obligatoire : chaque consultation est tracée (REG-05).",
    )
    start = forms.DateField(label="Du", required=False, widget=DATE_INPUT)
    end = forms.DateField(label="Au", required=False, widget=DATE_INPUT)
    q = forms.CharField(label="Rechercher", max_length=120, required=False)


class RectifyForm(forms.Form):
    reason = forms.CharField(label="Motif de la rectification", max_length=300)
    description = forms.CharField(label="Désignation", max_length=300)
    identification = forms.CharField(label="Identification", max_length=120)
    price = forms.DecimalField(label="Prix (€)", min_value=0, decimal_places=2, max_digits=12)
    payment_method = forms.ChoiceField(label="Mode de règlement")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["payment_method"].choices = _choices("payment")
