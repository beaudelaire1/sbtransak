"""Gestion du lot 2 (SPEC §10.3 `/gestion/achats/`, `/gestion/registre/`) : écrans, permissions, registre."""

from decimal import Decimal

import pytest
from django.urls import reverse

from apps.catalog import api as catalog
from apps.catalog.tests.fixtures import reference
from apps.inventory import api as inventory
from apps.parts import api as parts
from apps.procurement import api as procurement
from apps.registry.models import RegisterAccess, RegisterEntry
from conftest import make_staff

pytestmark = pytest.mark.django_db

SELLER_POST = {
    "seller_kind": "PERSON",
    "first_name": "Jean",
    "last_name": "Dupont",
    "phone": "0694 22 33 44",
    "address": "12 rue Lallouette, 97300 Cayenne",
    "document_type": "ID_CARD",
    "document_number": "X4RTBPFW4",
}


@pytest.fixture
def boss_user():
    return make_staff("boss@example.test", "DIRECTION")


@pytest.fixture
def data(boss_user, ctx_for):
    boss = ctx_for(boss_user)
    ref = reference(boss)
    supplier = procurement.save_supplier(
        boss, company_name="Autodis Guyane", siret="12345678901234", address="ZI Collery", currency="EUR"
    )
    part = parts.create_part(
        boss,
        title="Filtre à huile",
        category_id=ref["pleaf"].pk,
        list_price=Decimal("19.90"),
        data={"condition": "NEW"},
    )
    procurement.save_offer(
        boss,
        supplier_id=supplier.pk,
        product_id=part.product_id,
        supplier_reference="FH-1",
        purchase_price=Decimal("8.50"),
        currency="EUR",
        availability="IN_STOCK",
    )
    order = procurement.create_order(boss, supplier_id=supplier.pk)
    procurement.set_order_line(
        boss, order_id=order.pk, product_id=part.product_id, quantity=4, unit_price=Decimal("8.50")
    )
    return {"boss": boss, "ref": ref, "supplier": supplier, "part": part, "order": order}


def test_every_lot2_screen_renders_for_direction(client, boss_user, data):
    client.force_login(boss_user)
    receipt = procurement.create_receipt(data["boss"], supplier_id=data["supplier"].pk)
    urls = [
        reverse("backoffice:dashboard"),
        reverse("backoffice:purchase_orders"),
        reverse("backoffice:purchase_orders") + "?statut=",
        reverse("backoffice:purchase_order", args=[data["order"].pk]),
        reverse("backoffice:receipts"),
        reverse("backoffice:receipt", args=[receipt.pk]),
        reverse("backoffice:suppliers"),
        reverse("backoffice:supplier", args=[data["supplier"].pk]),
        reverse("backoffice:direct_purchases"),
        reverse("backoffice:direct_purchase_create"),
        reverse("backoffice:supplier_returns"),
        reverse("backoffice:register"),
        reverse("backoffice:register_access"),
    ]
    for url in urls:
        response = client.get(url)
        assert response.status_code == 200, url
    assert "Commandes fournisseurs en cours" in client.get(reverse("backoffice:dashboard")).content.decode()


def test_order_to_posted_receipt_through_screens(client, boss_user, data, settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path
    client.force_login(boss_user)
    order = data["order"]
    response = client.post(reverse("backoffice:purchase_order_action", args=[order.pk, "envoyer"]))
    assert response.status_code == 302
    sent = procurement.order(order.pk)
    if sent.status != "SENT":  # WeasyPrint absent : l'envoi est refusé proprement, sans état partiel
        pytest.skip("Génération PDF indisponible dans cet environnement.")
    assert sent.number.startswith("BCF-") and sent.has_pdf
    response = client.post(reverse("backoffice:purchase_order_action", args=[order.pk, "receptionner"]))
    receipt_id = procurement.receipts(purchase_order_id=order.pk)[0].id
    assert response.url == reverse("backoffice:receipt", args=[receipt_id])
    line = procurement.receipt(receipt_id).lines[0]
    client.post(
        reverse("backoffice:receipt_action", args=[receipt_id, "quantites"]),
        {f"q-{line.id}": "3", f"id-{line.id}": ""},
    )
    assert procurement.receipt(receipt_id).lines[0].quantity == 3
    client.post(
        reverse("backoffice:receipt_action", args=[receipt_id, "frais"]),
        {"kind": "FREIGHT", "amount": "6.00", "allocation_method": "BY_VALUE", "label": "Fret"},
    )
    page = client.get(reverse("backoffice:receipt", args=[receipt_id])).content.decode()
    assert "10,5000" in page  # 8,50 + 6,00 / 3 : coût unitaire prévu
    client.post(reverse("backoffice:receipt_action", args=[receipt_id, "valider"]))
    assert procurement.receipt(receipt_id).status == "POSTED"
    assert procurement.order(order.pk).status == "PARTIALLY_RECEIVED"
    stock = inventory.availability_for([data["part"].product_id])[data["part"].product_id]
    assert stock.on_hand == 3


def test_supplier_identity_is_editable(client, boss_user, data):
    client.force_login(boss_user)
    s = data["supplier"]
    payload = {
        "action": "save",
        "version": procurement.supplier(s.pk).version,
        "company_name": "Autodis Guyane SAS",
        "siret": "12345678901234",
        "email": "achats@autodis.test",
        "phone": "",
        "address": "ZI Collery",
        "supplier_type": "DISTRIBUTOR",
        "currency": "EUR",
        "payment_terms_days": "45",
        "is_active": "on",
    }
    response = client.post(reverse("backoffice:supplier", args=[s.pk]), payload)
    assert response.status_code == 302
    view = procurement.supplier(s.pk)
    assert (view.name, view.email, view.payment_terms_days) == (
        "Autodis Guyane SAS",
        "achats@autodis.test",
        45,
    )


def test_direct_purchase_screen_creates_part_stock_and_register_entry(client, boss_user, data):
    client.force_login(boss_user)
    payload = {
        **SELLER_POST,
        "kind": "BUYBACK",
        "product_mode": "NEW_PART",
        "title": "Alternateur d'occasion",
        "category_id": str(data["ref"]["pleaf"].pk),
        "condition": "USED",
        "list_price": "120",
        "identification": "ALT-778",
        "price": "45",
        "payment_method": "CASH",
    }
    response = client.post(reverse("backoffice:direct_purchase_create"), payload)
    assert response.status_code == 302, response.content.decode()[:2000]
    entry = RegisterEntry.objects.get()
    assert entry.identification == "ALT-778" and entry.price == Decimal("45.00")
    assert "X4RTBPFW4" not in entry.seller_identity  # chiffrée au repos
    assert inventory.availability_for([entry.product_id])[entry.product_id].on_hand == 1


def test_direct_purchase_missing_identity_creates_nothing(client, boss_user, data):
    client.force_login(boss_user)
    payload = {
        **SELLER_POST,
        "document_number": "",
        "kind": "BUYBACK",
        "product_mode": "NEW_PART",
        "title": "Démarreur",
        "category_id": str(data["ref"]["pleaf"].pk),
        "condition": "USED",
        "price": "30",
        "payment_method": "CASH",
    }
    response = client.post(reverse("backoffice:direct_purchase_create"), payload)
    assert response.status_code == 422
    assert not RegisterEntry.objects.exists()
    assert not catalog.staff_products(query="Démarreur")  # la fiche n'est pas créée non plus


def _register_one(client, data) -> RegisterEntry:
    payload = {
        **SELLER_POST,
        "kind": "BUYBACK",
        "product_mode": "NEW_PART",
        "title": "Boîte de vitesses",
        "category_id": str(data["ref"]["pleaf"].pk),
        "condition": "USED",
        "identification": "BV-12",
        "price": "300",
        "payment_method": "TRANSFER",
    }
    assert client.post(reverse("backoffice:direct_purchase_create"), payload).status_code == 302
    return RegisterEntry.objects.get()


def test_register_requires_a_reason_and_traces_every_access(client, boss_user, data):
    client.force_login(boss_user)
    entry = _register_one(client, data)
    page = client.get(reverse("backoffice:register")).content.decode()
    assert "BV-12" not in page and not RegisterAccess.objects.exists()
    page = client.get(reverse("backoffice:register"), {"reason": "Contrôle mensuel"}).content.decode()
    assert "BV-12" in page
    assert RegisterAccess.objects.get().action == "LIST"
    detail = client.get(reverse("backoffice:register_entry", args=[entry.pk]))
    assert "X4RTBPFW4" not in detail.content.decode()
    detail = client.post(reverse("backoffice:register_entry", args=[entry.pk]), {"reason": ""})
    assert "X4RTBPFW4" not in detail.content.decode()
    detail = client.post(reverse("backoffice:register_entry", args=[entry.pk]), {"reason": "Réquisition"})
    assert "X4RTBPFW4" in detail.content.decode() and detail["Cache-Control"] == "no-store"
    assert RegisterAccess.objects.filter(action="VIEW", entry=entry).count() == 1
    log = client.get(reverse("backoffice:register_access")).content.decode()
    assert "Réquisition" in log and "Contrôle mensuel" in log


def test_register_rectification_keeps_original(client, boss_user, data):
    client.force_login(boss_user)
    entry = _register_one(client, data)
    response = client.post(
        reverse("backoffice:register_rectify", args=[entry.pk]),
        {
            "reason": "Erreur de saisie du numéro",
            "description": entry.description,
            "identification": "BV-21",
            "price": "300",
            "payment_method": "TRANSFER",
        },
    )
    assert response.status_code == 302
    fix = RegisterEntry.objects.get(rectifies=entry)
    assert fix.number == entry.number + 1 and fix.identification == "BV-21"
    assert RegisterEntry.objects.get(pk=entry.pk).identification == "BV-12"


def test_register_export_needs_reason_and_is_traced(client, boss_user, data):
    client.force_login(boss_user)
    _register_one(client, data)
    response = client.post(reverse("backoffice:register_export"), {"reason": ""})
    assert response.status_code == 302 and not RegisterAccess.objects.exists()
    response = client.post(reverse("backoffice:register_export"), {"reason": "Contrôle gendarmerie"})
    if response.status_code == 302:
        pytest.skip("Génération PDF indisponible dans cet environnement.")
    assert response["Content-Type"] == "application/pdf" and response.content.startswith(b"%PDF")
    assert RegisterAccess.objects.get().action == "EXPORT"


@pytest.mark.parametrize(
    ("role", "url_name", "allowed"),
    [
        ("GESTIONNAIRE_CATALOGUE", "backoffice:purchase_orders", False),
        ("GESTIONNAIRE_CATALOGUE", "backoffice:register", False),
        ("COMMERCIAL", "backoffice:direct_purchase_create", True),
        ("COMMERCIAL", "backoffice:purchase_orders", False),
        ("COMMERCIAL", "backoffice:register", False),
        ("PREPARATEUR", "backoffice:receipts", True),
        ("PREPARATEUR", "backoffice:register", False),
        ("COMPTABILITE", "backoffice:register", True),
        ("COMPTABILITE", "backoffice:direct_purchase_create", False),
    ],
)
def test_lot2_permissions(client, data, role, url_name, allowed):
    client.force_login(make_staff(f"{role.lower()}@example.test", role))
    status = client.get(reverse(url_name)).status_code
    assert (status == 200) if allowed else (status == 403)


def test_preparer_sees_orders_without_purchase_prices(client, data):
    client.force_login(make_staff("prep@example.test", "PREPARATEUR"))
    page = client.get(reverse("backoffice:purchase_order", args=[data["order"].pk])).content.decode()
    assert "Filtre à huile" in page and "8,50" not in page
    assert "Ajouter ou modifier la ligne" not in page
