"""Formulaires de la gestion du catalogue, du référentiel et du stock (lot 1).

Les listes de choix viennent des façades : la gestion ne connaît pas les modèles.
"""

from __future__ import annotations

from django import forms

from apps.autodata import api as autodata
from apps.catalog import api as catalog
from apps.inventory import api as inventory
from apps.parts import api as parts
from apps.vehicles import api as vehicles

DATE_INPUT = forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")
DATETIME_INPUT = forms.DateTimeInput(attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M")


def _blank(choices, label="—"):
    return [("", label), *choices]


def category_choices(kind: str) -> list[tuple[str, str]]:
    return [(str(c.id), ("— " * c.depth) + c.name) for c in catalog.categories(kind)]


class ProductBaseForm(forms.Form):
    title = forms.CharField(label="Titre", max_length=200)
    category_id = forms.TypedChoiceField(label="Catégorie", coerce=str, required=False)
    description = forms.CharField(
        label="Description publique", required=False, widget=forms.Textarea(attrs={"rows": 5})
    )
    tax_category = forms.ChoiceField(label="Catégorie de taxe", initial="STANDARD")
    slug = forms.SlugField(
        label="Adresse de la fiche (slug)",
        required=False,
        help_text="Laissez vide pour la générer. Un changement garde l'ancienne adresse en redirection.",
    )

    KIND = ""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["category_id"].choices = _blank(category_choices(self.KIND), "Choisir")
        self.fields["tax_category"].choices = catalog.choice_sets()["tax"]

    def clean_category_id(self):
        return self.cleaned_data["category_id"] or None


class VehicleForm(ProductBaseForm):
    KIND = "VEHICLE"
    list_price = forms.DecimalField(
        label="Prix de vente TTC (€)", min_value=0, decimal_places=2, max_digits=12, required=False
    )
    model_id = forms.ChoiceField(label="Modèle")
    configuration_id = forms.ChoiceField(label="Motorisation (référentiel)", required=False)
    version_label = forms.CharField(label="Finition / version", max_length=120, required=False)
    condition = forms.ChoiceField(label="État")
    vin = forms.CharField(label="VIN", max_length=20, required=False)
    registration_number = forms.CharField(label="Immatriculation", max_length=12, required=False)
    year = forms.IntegerField(label="Année", min_value=1950, max_value=2100, required=False)
    first_registration_date = forms.DateField(
        label="1re mise en circulation", required=False, widget=DATE_INPUT
    )
    mileage_km = forms.IntegerField(label="Kilométrage", min_value=0, required=False)
    fuel_type = forms.ChoiceField(label="Carburant", required=False)
    gearbox = forms.ChoiceField(label="Boîte", required=False)
    transmission = forms.ChoiceField(label="Transmission", required=False)
    body_type = forms.ChoiceField(label="Carrosserie", required=False)
    exterior_color = forms.CharField(label="Couleur extérieure", max_length=40, required=False)
    interior_color = forms.CharField(label="Intérieur", max_length=40, required=False)
    doors = forms.IntegerField(label="Portes", min_value=1, max_value=9, required=False)
    seats = forms.IntegerField(label="Places", min_value=1, max_value=12, required=False)
    power_hp = forms.IntegerField(label="Puissance (ch)", min_value=1, max_value=2000, required=False)
    fiscal_power = forms.IntegerField(
        label="Puissance fiscale (CV)", min_value=1, max_value=200, required=False
    )
    commercial_warranty_months = forms.IntegerField(
        label="Garantie commerciale (mois)", min_value=0, max_value=120, required=False
    )
    commercial_warranty_terms = forms.CharField(
        label="Conditions de garantie", required=False, widget=forms.Textarea(attrs={"rows": 2})
    )
    feature_ids = forms.MultipleChoiceField(
        label="Équipements", required=False, widget=forms.CheckboxSelectMultiple
    )

    TECH = (
        "model_id", "configuration_id", "version_label", "condition", "vin", "registration_number", "year",
        "first_registration_date", "mileage_km", "fuel_type", "gearbox", "transmission", "body_type",
        "exterior_color", "interior_color", "doors", "seats", "power_hp", "fiscal_power",
        "commercial_warranty_months", "commercial_warranty_terms",
    )  # fmt: skip

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        ch = vehicles.choices()
        self.fields["model_id"].choices = _blank(
            [(str(m.id), m.full_name) for m in autodata.all_models()], "Choisir"
        )
        self.fields["configuration_id"].choices = _blank(
            [(str(c.id), c.full_label) for c in autodata.all_configurations()]
        )
        self.fields["condition"].choices = list(ch["condition"].items())
        for name, key in (
            ("fuel_type", "fuel"),
            ("gearbox", "gearbox"),
            ("transmission", "transmission"),
            ("body_type", "body"),
        ):
            self.fields[name].choices = _blank(list(ch[key].items()))
        self.fields["feature_ids"].choices = [
            (str(f.id), f"{f.family_label} · {f.name}") for f in autodata.features()
        ]

    def data_dict(self) -> dict:
        d = self.cleaned_data
        out = {k: d.get(k) for k in self.TECH}
        for k in ("configuration_id", "fuel_type", "gearbox", "transmission", "body_type"):
            out[k] = out[k] or ("" if k not in ("configuration_id",) else None)
        return out


class PartForm(ProductBaseForm):
    KIND = "PART"
    list_price = forms.DecimalField(
        label="Prix de vente TTC (€)", min_value=0, decimal_places=2, max_digits=12, required=False
    )
    brand_id = forms.ChoiceField(label="Marque", required=False)
    condition = forms.ChoiceField(label="État")
    condition_grade = forms.ChoiceField(label="Grade (occasion)", required=False)
    unique_item = forms.BooleanField(label="Pièce unique (suivie à l'unité)", required=False)
    technical_description = forms.CharField(
        label="Description technique", required=False, widget=forms.Textarea(attrs={"rows": 3})
    )
    customs_code = forms.CharField(label="Code douanier", max_length=12, required=False)
    donor_vin = forms.CharField(label="VIN du véhicule donneur", max_length=17, required=False)
    commercial_warranty_months = forms.IntegerField(
        label="Garantie commerciale (mois)", min_value=0, max_value=120, required=False
    )
    commercial_warranty_terms = forms.CharField(
        label="Conditions de garantie", required=False, widget=forms.Textarea(attrs={"rows": 2})
    )
    oem_refs = forms.CharField(
        label="Références OEM", required=False, help_text="Séparées par des virgules (création uniquement)."
    )
    manufacturer_refs = forms.CharField(
        label="Références fabricant",
        required=False,
        help_text="Séparées par des virgules (création uniquement).",
    )

    TECH = (
        "brand_id",
        "condition",
        "condition_grade",
        "technical_description",
        "customs_code",
        "donor_vin",
        "commercial_warranty_months",
        "commercial_warranty_terms",
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        sets = parts.choice_sets()
        self.fields["brand_id"].choices = _blank([(str(b.id), b.name) for b in catalog.brands()])
        self.fields["condition"].choices = sets["condition"]
        self.fields["condition_grade"].choices = _blank(sets["grade"])

    def data_dict(self) -> dict:
        d = self.cleaned_data
        out = {k: d.get(k) for k in self.TECH}
        out["brand_id"] = out["brand_id"] or None
        return out

    def references(self) -> list[tuple[str, str]]:
        refs = []
        for kind, field in (("OEM", "oem_refs"), ("MANUFACTURER", "manufacturer_refs")):
            refs += [(kind, v.strip()) for v in (self.cleaned_data.get(field) or "").split(",") if v.strip()]
        return refs


class PriceForm(forms.Form):
    list_price = forms.DecimalField(
        label="Nouveau prix TTC (€)", min_value=0, decimal_places=2, max_digits=12
    )


class ImageUploadForm(forms.Form):
    image = forms.ImageField(label="Photo")
    alt_text = forms.CharField(
        label="Texte alternatif",
        max_length=200,
        help_text="Décrivez la photo pour les personnes malvoyantes.",
    )


class CostLineForm(forms.Form):
    kind = forms.ChoiceField(label="Nature")
    amount = forms.DecimalField(label="Montant (€)", min_value=0, decimal_places=2, max_digits=12)
    description = forms.CharField(label="Détail", max_length=200, required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["kind"].choices = list(vehicles.choices()["cost"].items())


class ReasonForm(forms.Form):
    reason = forms.CharField(label="Motif", max_length=300)


class ReferenceForm(forms.Form):
    kind = forms.ChoiceField(label="Type")
    value = forms.CharField(label="Référence", max_length=60)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["kind"].choices = parts.choice_sets()["reference"]


class FitmentForm(forms.Form):
    configuration_id = forms.ChoiceField(label="Configuration")
    status = forms.ChoiceField(label="Statut")
    source = forms.CharField(
        label="Source de vérification",
        max_length=200,
        required=False,
        help_text="Obligatoire pour une compatibilité confirmée.",
    )
    notes = forms.CharField(label="Notes", max_length=300, required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["configuration_id"].choices = _blank(
            [(str(c.id), c.full_label) for c in autodata.all_configurations()], "Choisir"
        )
        self.fields["status"].choices = parts.choice_sets()["fitment"]


class CategoryForm(forms.Form):
    name = forms.CharField(label="Nom", max_length=120)
    kind = forms.ChoiceField(label="Type")
    parent_id = forms.ChoiceField(label="Catégorie parente", required=False)
    position = forms.IntegerField(label="Ordre", min_value=0, initial=0, required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["kind"].choices = catalog.choice_sets()["category_kind"]
        self.fields["parent_id"].choices = _blank(
            [(str(c.id), f"{c.kind} · {'— ' * c.depth}{c.name}") for c in catalog.categories()],
            "Aucune (racine)",
        )


class BrandForm(forms.Form):
    name = forms.CharField(label="Nom", max_length=120)
    oem_make_id = forms.ChoiceField(label="Constructeur correspondant", required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["oem_make_id"].choices = _blank([(str(m.id), m.name) for m in autodata.makes()])


class PromotionForm(forms.Form):
    name = forms.CharField(label="Nom", max_length=120)
    kind = forms.ChoiceField(label="Type de remise")
    value = forms.DecimalField(label="Valeur", min_value=0, decimal_places=2, max_digits=12)
    starts_at = forms.DateTimeField(label="Début", widget=DATETIME_INPUT)
    ends_at = forms.DateTimeField(label="Fin", widget=DATETIME_INPUT)
    is_active = forms.BooleanField(label="Active", required=False, initial=True)
    product_skus = forms.CharField(
        label="Produits (références internes)",
        required=False,
        help_text="VH-000001, PC-000002… séparées par des virgules.",
    )
    category_ids = forms.MultipleChoiceField(
        label="Catégories", required=False, widget=forms.CheckboxSelectMultiple
    )
    version = forms.IntegerField(widget=forms.HiddenInput, required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["kind"].choices = catalog.choice_sets()["promotion_kind"]
        self.fields["category_ids"].choices = [
            (str(c.id), f"{'— ' * c.depth}{c.name}") for c in catalog.categories()
        ]

    def clean_product_skus(self):
        ids, unknown = [], []
        for sku in [s.strip() for s in (self.cleaned_data.get("product_skus") or "").split(",") if s.strip()]:
            pid = catalog.product_id_by_sku(sku, public_only=False)
            (ids if pid else unknown).append(pid or sku)
        if unknown:
            raise forms.ValidationError(f"Références inconnues : {', '.join(unknown)}.")
        return ids


class MakeForm(forms.Form):
    name = forms.CharField(label="Constructeur", max_length=80)


class ModelForm(forms.Form):
    make_id = forms.ChoiceField(label="Constructeur")
    name = forms.CharField(label="Modèle", max_length=80)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["make_id"].choices = _blank([(str(m.id), m.name) for m in autodata.makes()], "Choisir")


class ConfigurationForm(forms.Form):
    model_id = forms.ChoiceField(label="Modèle")
    label = forms.CharField(label="Libellé (motorisation)", max_length=120)
    year_from = forms.IntegerField(label="De l'année", min_value=1950, max_value=2100)
    year_to = forms.IntegerField(label="À l'année", min_value=1950, max_value=2100, required=False)
    engine_code = forms.CharField(label="Code moteur", max_length=30, required=False)
    fuel_type = forms.ChoiceField(label="Carburant", required=False)
    engine_capacity_cc = forms.IntegerField(label="Cylindrée (cm³)", min_value=0, required=False)
    power_kw = forms.IntegerField(label="Puissance (kW)", min_value=0, required=False)
    power_hp = forms.IntegerField(label="Puissance (ch)", min_value=0, required=False)
    body_type = forms.ChoiceField(label="Carrosserie", required=False)
    source = forms.CharField(label="Source", max_length=120, required=False, initial="Saisie manuelle")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        ch = vehicles.choices()
        self.fields["model_id"].choices = _blank(
            [(str(m.id), m.full_name) for m in autodata.all_models()], "Choisir"
        )
        self.fields["fuel_type"].choices = _blank(list(ch["fuel"].items()))
        self.fields["body_type"].choices = _blank(list(ch["body"].items()))

    def data_dict(self) -> dict:
        return {k: v for k, v in self.cleaned_data.items() if k != "model_id"}


class FeatureForm(forms.Form):
    family = forms.ChoiceField(label="Famille")
    name = forms.CharField(label="Équipement", max_length=80)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["family"].choices = list(autodata.FeatureFamily.choices)


class AdjustmentForm(forms.Form):
    delta = forms.IntegerField(label="Variation (+ entrée, − sortie)")
    reason = forms.ChoiceField(label="Motif")
    comment = forms.CharField(label="Commentaire", max_length=300)
    unit_cost = forms.DecimalField(
        label="Coût unitaire (€) pour une entrée",
        min_value=0,
        decimal_places=4,
        max_digits=14,
        required=False,
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["reason"].choices = list(inventory.AdjustmentReason.choices)


class MinimumForm(forms.Form):
    minimum_quantity = forms.IntegerField(label="Seuil minimal", min_value=0)


class CountOpenForm(forms.Form):
    label = forms.CharField(label="Intitulé", max_length=120)
    category_id = forms.ChoiceField(label="Catégorie de pièces", required=False)
    brand_id = forms.ChoiceField(label="Marque", required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["category_id"].choices = _blank(category_choices("PART"), "Toutes")
        self.fields["brand_id"].choices = _blank([(str(b.id), b.name) for b in catalog.brands()], "Toutes")
