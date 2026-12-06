"""Imports et exports Excel de la gestion (D-21) : modèles, prix en masse, inventaire, listes."""

import io
from decimal import Decimal

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from openpyxl import Workbook, load_workbook

from apps.catalog import api as catalog
from apps.catalog.tests.fixtures import ready_vehicle, reference
from apps.core.models import AccessLogEntry, OutboxEvent
from apps.core.spreadsheets import XLSX_TYPE
from apps.inventory import api as inventory
from apps.parties.models import Party
from apps.parts import api as parts
from conftest import make_staff

pytestmark = pytest.mark.django_db


@pytest.fixture
def boss_user():
    return make_staff("boss@example.test", "DIRECTION")


@pytest.fixture
def data(boss_user, ctx_for):
    boss = ctx_for(boss_user)
    ref = reference(boss)
    vehicle = ready_vehicle(boss, ref)
    part = parts.create_part(
        boss,
        title="Plaquettes avant",
        category_id=ref["pleaf"].pk,
        list_price=Decimal("49.90"),
        data={"condition": "NEW", "brand_id": ref["brand"].pk},
        references=[("OEM", "04465-0K240")],
    )
    inventory.adjust_stock(
        boss,
        product_id=part.product_id,
        tracking="BULK",
        delta=12,
        reason="INITIAL",
        comment="Stock initial",
        unit_cost=Decimal("20"),
    )
    sku = catalog.get_product(part.product_id).sku
    return {"boss": boss, "ref": ref, "vehicle": vehicle, "part": part, "sku": sku}


def _sheet(response, index: int = 0):
    assert response.status_code == 200, response.content[:300]
    assert response["Content-Type"] == XLSX_TYPE
    assert response["Content-Disposition"].startswith("attachment;")
    return load_workbook(io.BytesIO(response.content)).worksheets[index]


def _rows(ws) -> list[list]:
    return [list(r) for r in ws.iter_rows(values_only=True)]


def _xlsx_upload(rows, name: str = "fichier.xlsx") -> SimpleUploadedFile:
    wb = Workbook()
    for row in rows:
        wb.active.append(row)
    out = io.BytesIO()
    wb.save(out)
    return SimpleUploadedFile(name, out.getvalue(), content_type=XLSX_TYPE)


# --- Modèles et imports --------------------------------------------------------------------------


@pytest.mark.parametrize("kind", ["parts", "clients", "prices"])
def test_template_download_per_kind(client, boss_user, data, kind):
    client.force_login(boss_user)
    response = client.get(reverse("backoffice:import"), {"type": kind, "modele": "1"})
    wb = load_workbook(io.BytesIO(response.content))
    assert response["Content-Type"] == XLSX_TYPE
    assert "Aide" in wb.sheetnames
    if kind == "parts":
        assert {"Catégories", "Marques"} <= set(wb.sheetnames)
    if kind == "prices":
        rows = _rows(wb.worksheets[0])
        assert rows[0] == ["reference_interne", "titre", "categorie", "prix_actuel", "prix"]
        assert [data["sku"], "Plaquettes avant"] == rows[[r[0] for r in rows].index(data["sku"])][:2]


def test_template_refused_without_permission(client, commercial):
    client.force_login(commercial)  # prospects oui, catalogue et prix non
    assert client.get(reverse("backoffice:import"), {"type": "prices", "modele": "1"}).status_code == 403
    assert client.get(reverse("backoffice:import"), {"type": "clients", "modele": "1"}).status_code == 200


def test_price_import_simulation_then_real(client, boss_user, data):
    client.force_login(boss_user)
    upload = [
        ["reference_interne", "titre", "prix"],
        [data["sku"], "Plaquettes avant", 54.5],
        ["INCONNUE", "?", 10],
        [data["sku"], "doublon négatif", -1],
    ]
    sim = client.post(
        reverse("backoffice:import"), {"kind": "prices", "mode": "simulation", "file": _xlsx_upload(upload)}
    )
    html = sim.content.decode()
    assert "Prix 49.90 € → 54.50 €" in html and "Référence interne inconnue" in html
    assert catalog.get_product(data["part"].product_id).list_price == Decimal("49.90")
    assert not OutboxEvent.objects.filter(name="catalog.price_changed.v1").exists()

    real = client.post(
        reverse("backoffice:import"), {"kind": "prices", "mode": "import", "file": _xlsx_upload(upload)}
    )
    assert real.status_code == 200 and "1 mis à jour" in real.content.decode()
    assert catalog.get_product(data["part"].product_id).list_price == Decimal("54.50")
    assert OutboxEvent.objects.filter(name="catalog.price_changed.v1").count() == 1

    again = client.post(
        reverse("backoffice:import"), {"kind": "prices", "mode": "import", "file": _xlsx_upload(upload[:2])}
    )
    assert "Prix inchangé" in again.content.decode()


def test_parts_import_reads_xlsx(client, boss_user, data):
    client.force_login(boss_user)
    upload = [
        ["reference_interne", "titre", "etat", "prix", "categorie", "quantite", "cout_unitaire"],
        ["XL-001", "Filtre à air", "neuf", 19.9, data["ref"]["pleaf"].slug, 3, 8.5],
    ]
    response = client.post(
        reverse("backoffice:import"), {"kind": "parts", "mode": "import", "file": _xlsx_upload(upload)}
    )
    assert response.status_code == 200
    pid = catalog.product_id_by_sku("XL-001", public_only=False)
    assert pid is not None and catalog.get_product(pid).list_price == Decimal("19.90")
    assert inventory.availability_for([pid])[pid].on_hand == 3


# --- Inventaire par feuille ----------------------------------------------------------------------


def test_count_sheet_round_trip_is_all_or_nothing(client, boss_user, data):
    client.force_login(boss_user)
    count = inventory.open_count(
        data["boss"], label="Inventaire", product_ids=[data["part"].product_id], scope={}
    )
    url = reverse("backoffice:count_detail", args=[count.pk])
    rows = _rows(_sheet(client.get(url, {"export": "xlsx"})))
    assert rows[0] == ["reference_interne", "titre", "attendu", "quantite_comptee"]
    assert rows[1][:3] == [data["sku"], "Plaquettes avant", 12]

    bad = [rows[0], [data["sku"], "", 12, 10], ["AUTRE", "", 0, 1]]
    client.post(url, {"action": "import", "file": _xlsx_upload(bad)})
    assert count.lines.get().counted is None  # une ligne fausse : rien n'est enregistré

    good = [rows[0], [data["sku"], "", 12, 10]]
    response = client.post(url, {"action": "import", "file": _xlsx_upload(good)}, follow=True)
    assert "1 quantité(s) comptée(s) importée(s)" in response.content.decode()
    assert count.lines.get().counted == 10
    assert inventory.availability_for([data["part"].product_id])[data["part"].product_id].on_hand == 12


# --- Exports des listes ---------------------------------------------------------------------------


def test_list_exports_follow_filters(client, boss_user, data):
    client.force_login(boss_user)
    parts_rows = _rows(_sheet(client.get(reverse("backoffice:parts"), {"export": "xlsx", "q": "Plaquettes"})))
    assert any(data["sku"] in r for r in parts_rows[1:])
    empty = _rows(
        _sheet(client.get(reverse("backoffice:parts"), {"export": "xlsx", "q": "zzzz-introuvable"}))
    )
    assert len(empty) == 1  # en-têtes seuls
    vehicle_rows = _rows(_sheet(client.get(reverse("backoffice:vehicles"), {"export": "xlsx"})))
    assert len(vehicle_rows) == 2
    stock_rows = _rows(_sheet(client.get(reverse("backoffice:stock"), {"export": "xlsx", "type": "PART"})))
    line = next(r for r in stock_rows if r[0] == data["sku"])
    assert line[4] == 12 and "coût moyen (PMP)" in stock_rows[0]


def test_costs_are_never_exported_without_view_costs(client, commercial, data):
    client.force_login(commercial)
    for name in ("parts", "vehicles", "stock"):
        header = " ".join(
            str(h) for h in _rows(_sheet(client.get(reverse(f"backoffice:{name}"), {"export": "xlsx"})))[0]
        )
        assert "PMP" not in header and "coût" not in header.lower(), name


def test_customer_export_is_traced(client, boss_user, data):
    client.force_login(boss_user)
    Party.objects.create(first_name="Anne", last_name="Martin", email="anne@example.test")
    rows = _rows(_sheet(client.get(reverse("backoffice:customers"), {"export": "xlsx"})))
    assert any("anne@example.test" in r for r in rows)
    entry = AccessLogEntry.objects.get(resource_type="export.clients")
    assert entry.actor_id == boss_user.pk and entry.resource_id == str(len(rows) - 1)


@pytest.mark.parametrize(
    ("name", "params", "first_column"),
    [
        ("orders", {"statut": ""}, "numero"),
        ("invoices", {}, "numero"),
        ("payments", {}, "recu_le"),
        (
            "accounting_exports",
            {"journal": "ventes", "format": "xlsx", "start": "2026-01-01", "end": "2026-12-31"},
            "Date",
        ),
        (
            "accounting_exports",
            {"journal": "encaissements", "format": "xlsx", "start": "2026-01-01", "end": "2026-12-31"},
            "Date",
        ),
        ("indicators", {"export": "tableau", "format": "xlsx"}, "Indicateur"),
        ("indicators", {"export": "historique", "format": "xlsx"}, "Jour"),
    ],
)
def test_sales_billing_and_reporting_exports(client, boss_user, name, params, first_column):
    client.force_login(boss_user)
    query = {"export": "xlsx", **params} if name != "indicators" and "journal" not in params else params
    ws = _sheet(client.get(reverse(f"backoffice:{name}"), query))
    assert ws["A1"].value == first_column


def test_journal_xlsx_types_amounts_and_dates():
    from datetime import date

    from apps.backoffice.web.billing import _typed

    header = ["Date", "Pièce", "Total HT", "TVA", "Total TTC"]
    assert _typed(header, [["2026-12-05", "F-1", "-1234,50", "0,00", ""]]) == [
        [date(2026, 12, 5), "F-1", Decimal("-1234.50"), Decimal("0.00"), ""]
    ]


def test_list_pages_offer_the_excel_buttons(client, boss_user, data):
    client.force_login(boss_user)
    for name in ("parts", "vehicles", "stock", "customers", "orders", "invoices", "payments"):
        html = client.get(reverse(f"backoffice:{name}")).content.decode()
        assert "export=xlsx" in html and "Exporter (Excel)" in html, name
