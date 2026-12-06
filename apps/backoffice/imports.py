"""Imports par fichier Excel (.xlsx) ou CSV : reprise des pièces et des clients (D-21), prix en masse.

Chaque ligne passe par le cas d'usage habituel (permissions, règles métier, audit). En simulation,
tout est exécuté puis annulé : l'aperçu montre exactement ce que l'import ferait.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

from django.db import transaction

from apps.catalog import api as catalog
from apps.core import spreadsheets
from apps.core.errors import BusinessRuleViolation
from apps.core.usecase import UseCaseContext
from apps.crm import api as crm
from apps.inventory import api as inventory
from apps.parts import api as parts

PART_COLUMNS = (
    "reference_interne",
    "titre",
    "categorie",
    "etat",
    "grade",
    "prix",
    "marque",
    "references_oem",
    "description",
    "quantite",
    "cout_unitaire",
)
CLIENT_COLUMNS = ("prenom", "nom", "email", "telephone")
# Mise à jour des prix : le fichier exporté « prix actuels » se réimporte tel quel ; seules
# « reference_interne » et « prix » sont lues, les autres colonnes sont là pour se repérer.
PRICE_COLUMNS = ("reference_interne", "titre", "categorie", "prix_actuel", "prix")
REQUIRED = {"parts": ("titre", "etat", "prix"), "clients": (), "prices": ("reference_interne", "prix")}

CONDITIONS = {
    "neuf": "NEW",
    "new": "NEW",
    "occasion": "USED",
    "used": "USED",
    "reconditionne": "REFURBISHED",
    "reconditionné": "REFURBISHED",
    "refurbished": "REFURBISHED",
}


ImportFileError = spreadsheets.SpreadsheetError


@dataclass
class RowResult:
    line: int
    label: str
    status: str  # created | updated | existing | error
    message: str = ""


@dataclass
class ImportReport:
    kind: str
    dry_run: bool
    rows: list[RowResult] = field(default_factory=list)

    @property
    def created(self) -> int:
        return sum(r.status == "created" for r in self.rows)

    @property
    def updated(self) -> int:
        return sum(r.status == "updated" for r in self.rows)

    @property
    def existing(self) -> int:
        return sum(r.status == "existing" for r in self.rows)

    @property
    def errors(self) -> int:
        return sum(r.status == "error" for r in self.rows)


def _decimal(value: str, label: str) -> Decimal:
    try:
        d = Decimal(value.replace(" ", "").replace(" ", "").replace("€", "").replace(",", "."))
    except InvalidOperation as exc:
        raise BusinessRuleViolation("number", f"{label} invalide : « {value} ».") from exc
    if d < 0:
        raise BusinessRuleViolation("number", f"{label} négatif.")
    return d.quantize(Decimal("0.01"))


def _part_row(ctx: UseCaseContext, row: dict[str, str], lookups: dict) -> tuple[str, str]:
    sku = row.get("reference_interne", "")
    if sku and catalog.product_id_by_sku(sku, public_only=False):
        return "existing", "Référence interne déjà présente : ligne ignorée."
    condition = CONDITIONS.get(row["etat"].lower())
    if not condition:
        raise BusinessRuleViolation(
            "condition", f"État inconnu « {row['etat']} » (neuf, occasion, reconditionné)."
        )
    category_id = None
    if row.get("categorie"):
        category_id = lookups["categories"].get(row["categorie"].lower())
        if category_id is None:
            raise BusinessRuleViolation(
                "category", f"Catégorie inconnue « {row['categorie']} » (indiquez son identifiant d'URL)."
            )
    brand_id = None
    if row.get("marque"):
        brand_id = lookups["brands"].get(row["marque"].lower())
        if brand_id is None:
            raise BusinessRuleViolation("brand", f"Marque inconnue « {row['marque']} ».")
    quantity = 0
    if row.get("quantite"):
        if not row["quantite"].isdigit():
            raise BusinessRuleViolation("quantity", f"Quantité invalide « {row['quantite']} ».")
        quantity = int(row["quantite"])
    unit_cost = _decimal(row["cout_unitaire"], "Coût unitaire") if row.get("cout_unitaire") else None
    if quantity and unit_cost is None:
        raise BusinessRuleViolation(
            "unit_cost", "Le coût unitaire est obligatoire quand une quantité est indiquée."
        )
    refs = [("OEM", r.strip()) for r in row.get("references_oem", "").split("|") if r.strip()]
    part = parts.create_part(
        ctx,
        title=row["titre"],
        category_id=category_id,
        description=row.get("description", ""),
        list_price=_decimal(row["prix"], "Prix"),
        sku=sku,
        data={
            "condition": condition,
            "condition_grade": row.get("grade", "").upper(),
            "brand_id": brand_id,
            "tracking": "BULK",
        },
        references=refs,
    )
    if quantity:
        inventory.adjust_stock(
            ctx,
            product_id=part.product_id,
            tracking="BULK",
            delta=quantity,
            reason="INITIAL",
            comment="Reprise de données (import de fichier)",
            unit_cost=unit_cost,
        )
    return "created", f"Créée{f', stock initial {quantity}' if quantity else ''}."


def _client_row(ctx: UseCaseContext, row: dict[str, str], lookups: dict) -> tuple[str, str]:
    _, created = crm.import_client(
        ctx,
        first_name=row.get("prenom", ""),
        last_name=row.get("nom", ""),
        email=row.get("email", ""),
        phone=row.get("telephone", ""),
    )
    return (
        ("created", "Créé.") if created else ("existing", "Déjà connu (même e-mail ou téléphone) : rattaché.")
    )


def _price_row(ctx: UseCaseContext, row: dict[str, str], lookups: dict) -> tuple[str, str]:
    product_id = catalog.product_id_by_sku(row["reference_interne"], public_only=False)
    if product_id is None:
        raise BusinessRuleViolation("sku", f"Référence interne inconnue « {row['reference_interne']} ».")
    new_price = _decimal(row["prix"], "Prix")
    if new_price <= 0:
        raise BusinessRuleViolation("price", "Le prix doit être supérieur à 0.")
    current = catalog.get_product(product_id).list_price
    if new_price == current:
        return "existing", "Prix inchangé."
    catalog.change_price(ctx, product_id=product_id, list_price=new_price)
    return "updated", f"Prix {current} € → {new_price} €."


def run_import(ctx: UseCaseContext, kind: str, raw: bytes, *, dry_run: bool) -> ImportReport:
    if kind == "parts":
        rows = spreadsheets.read_table(raw, PART_COLUMNS, REQUIRED["parts"])
        lookups = {
            "categories": {c.slug.lower(): c.id for c in catalog.categories("PART")},
            "brands": {
                **{b.slug.lower(): b.id for b in catalog.brands()},
                **{b.name.lower(): b.id for b in catalog.brands()},
            },
        }
        handler: Callable = _part_row
        label = lambda r: r.get("titre") or r.get("reference_interne") or "?"  # noqa: E731
    elif kind == "clients":
        rows = spreadsheets.read_table(raw, CLIENT_COLUMNS, REQUIRED["clients"])
        lookups = {}
        handler = _client_row
        label = lambda r: " ".join(filter(None, [r.get("prenom"), r.get("nom")])) or r.get("email") or "?"  # noqa: E731
    elif kind == "prices":
        rows = spreadsheets.read_table(raw, PRICE_COLUMNS, REQUIRED["prices"])
        lookups = {}
        handler = _price_row
        label = lambda r: r.get("titre") or r.get("reference_interne") or "?"  # noqa: E731
    else:
        raise ImportFileError("Type d'import inconnu.")
    report = ImportReport(kind=kind, dry_run=dry_run)
    with transaction.atomic():
        for n, row in enumerate(rows, start=2):  # ligne 1 = en-têtes
            missing = [c for c in REQUIRED[kind] if not row.get(c)]
            if missing:
                report.rows.append(
                    RowResult(n, label(row), "error", f"Valeur manquante : {', '.join(missing)}.")
                )
                continue
            try:
                with transaction.atomic():
                    status, message = handler(ctx, row, lookups)
            except BusinessRuleViolation as exc:
                report.rows.append(RowResult(n, label(row), "error", exc.message))
                continue
            report.rows.append(RowResult(n, label(row), status, message))
        if dry_run:
            transaction.set_rollback(True)
    return report


# --- Modèles Excel téléchargeables ------------------------------------------------------------

COLUMN_HELP = {
    "reference_interne": "Référence interne (facultative à la création : générée si vide).",
    "titre": "Désignation affichée sur le site.",
    "categorie": "Identifiant d'URL de la catégorie (voir la feuille « Catégories »).",
    "etat": "neuf, occasion ou reconditionné.",
    "grade": "Grade d'occasion (A, B, C), facultatif.",
    "prix": "Prix de vente TTC en euros, ex. 64,90.",
    "marque": "Nom ou identifiant de la marque (voir la feuille « Marques »).",
    "references_oem": "Références constructeur séparées par « | ».",
    "description": "Texte libre.",
    "quantite": "Stock initial (nombre entier) ; exige « cout_unitaire ».",
    "cout_unitaire": "Coût d'achat unitaire en euros.",
    "prenom": "Prénom.",
    "nom": "Nom.",
    "email": "Adresse e-mail (un e-mail ou un téléphone par ligne).",
    "telephone": "Téléphone, ex. 0694 12 34 56.",
    "prix_actuel": "Prix actuel, pour information (non relu).",
}
EXAMPLES = {
    "parts": [
        "",
        "Plaquettes de frein avant Hilux",
        "plaquettes",
        "neuf",
        "",
        "64,90",
        "Bosch",
        "04465-0K240",
        "",
        "8",
        "28,00",
    ],
    "clients": ["Léa", "Martin", "lea.martin@example.fr", "0694 12 34 56"],
}


def template_sheets(kind: str) -> list[tuple[str, tuple, list]]:
    """Classeur prêt à remplir : la feuille 1 est celle qui est relue à l'import."""
    if kind == "prices":
        products = catalog.staff_products(limit=spreadsheets.MAX_ROWS)
        rows = [(p.sku, p.title, p.category_name, p.list_price, p.list_price) for p in products]
        return [("Prix", PRICE_COLUMNS, rows), _help_sheet(kind)]
    columns = PART_COLUMNS if kind == "parts" else CLIENT_COLUMNS
    sheets = [("Données", columns, [EXAMPLES[kind]]), _help_sheet(kind)]
    if kind == "parts":
        sheets.append(
            ("Catégories", ("categorie", "nom"), [(c.slug, c.path) for c in catalog.categories("PART")])
        )
        sheets.append(("Marques", ("marque", "identifiant"), [(b.name, b.slug) for b in catalog.brands()]))
    return sheets


def _help_sheet(kind: str) -> tuple[str, tuple, list]:
    columns = {"parts": PART_COLUMNS, "clients": CLIENT_COLUMNS, "prices": PRICE_COLUMNS}[kind]
    rows = [(c, "oui" if c in REQUIRED[kind] else "non", COLUMN_HELP.get(c, "")) for c in columns]
    return ("Aide", ("colonne", "obligatoire", "contenu attendu"), rows)
