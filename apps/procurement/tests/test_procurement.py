"""Achats (SPEC §5.8, §7.9, §7.10, §9.2) et critères d'acceptation du lot 2 (§14.2)."""

from decimal import Decimal

import pytest
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, connection, transaction

from apps.catalog.tests.fixtures import VEHICLE_DATA, reference
from apps.core.errors import BusinessRuleViolation
from apps.inventory import api as inventory
from apps.inventory.models import StockItem
from apps.parts import api as parts
from apps.procurement import api as procurement
from apps.procurement.models import GoodsReceipt, PurchaseOrder
from apps.registry.models import RegisterEntry
from conftest import make_staff

pytestmark = pytest.mark.django_db

SELLER = {
    "kind": "PERSON",
    "first_name": "Jean",
    "last_name": "Dupont",
    "phone": "0694 22 33 44",
    "address": "12 rue Lallouette, 97300 Cayenne",
    "birth_date": "1980-04-02",
    "birth_place": "Cayenne",
    "document_type": "ID_CARD",
    "document_number": "X4RTBPFW4",
    "document_issued_at": "2019-06-01",
    "document_issued_by": "Préfecture de la Guyane",
}


@pytest.fixture
def boss(ctx_for):
    return ctx_for(make_staff("boss@example.test", "DIRECTION"))


@pytest.fixture
def ref(boss):
    return reference(boss)


@pytest.fixture
def supplier(boss):
    return procurement.save_supplier(
        boss,
        company_name="Autodis Guyane",
        siret="12345678901234",
        address="ZI Collery, 97300 Cayenne",
        currency="USD",
    )


def new_part(ctx, ref, title="Filtre à huile", **data):
    return parts.create_part(
        ctx,
        title=title,
        category_id=ref["pleaf"].pk,
        list_price=Decimal("19.90"),
        data={"condition": "NEW", **data},
        unique_item=data.get("condition") == "USED",
    )


# --- Calculs (§9.2) ------------------------------------------------------------------------


def test_landed_cost_split_is_exact_to_the_cent():
    parts_ = procurement.split(Decimal("10.01"), [("a", Decimal("30")), ("b", Decimal("70"))])
    assert parts_ == {"a": Decimal("3.00"), "b": Decimal("7.01")}
    three = procurement.split(Decimal("100.00"), [(i, Decimal("1")) for i in range(3)])
    assert sum(three.values()) == Decimal("100.00") and sorted(three.values()) == [
        Decimal("33.33"),
        Decimal("33.33"),
        Decimal("33.34"),
    ]
    with pytest.raises(BusinessRuleViolation):
        procurement.split(Decimal("5"), [("a", Decimal("0"))])


def test_weighted_average_cost_matches_hand_calculation(boss, ref, supplier):
    """Critère du lot 2 : PMP vérifié sur un cas calculé à la main.

    Stock : 10 à 12,00 €. Réception : 5 à 10,00 USD, taux 0,90 → 9,00 € ; fret 10,00 € → +2,00 €/u.
    Coût reçu = 11,00 €. PMP = (10 × 12,00 + 5 × 11,00) / 15 = 175 / 15 = 11,6667 €.
    """
    part = new_part(boss, ref)
    inventory.adjust_stock(
        boss,
        product_id=part.product_id,
        tracking="BULK",
        delta=10,
        reason="INITIAL",
        comment="Initial",
        unit_cost=Decimal("12"),
    )
    order = procurement.create_order(
        boss, supplier_id=supplier.pk, lines=[(part.product_id, 5, Decimal("10"))]
    )
    procurement.send_order(boss, order_id=order.pk)
    receipt = procurement.create_receipt(boss, purchase_order_id=order.pk, exchange_rate=Decimal("0.9"))
    procurement.add_landed_cost(boss, receipt_id=receipt.pk, kind="FREIGHT", amount=Decimal("10.00"))
    procurement.post_receipt(boss, receipt_id=receipt.pk)
    line = procurement.receipt(receipt.pk).lines[0]
    assert line.allocated_landed_cost == Decimal("10.00") and line.unit_cost == Decimal("11.0000")
    item = StockItem.objects.get(product_id=part.product_id)
    assert item.on_hand == 15 and item.average_cost == Decimal("11.6667")


def test_foreign_currency_requires_exchange_rate(boss, ref, supplier):
    with pytest.raises(BusinessRuleViolation, match="taux de change"):
        procurement.create_receipt(boss, supplier_id=supplier.pk)


# --- Commandes et réceptions partielles (§7.9, PRC-04) ---------------------------------------


def test_partial_receipt_then_complete(boss, ref, supplier):
    part = new_part(boss, ref)
    order = procurement.create_order(
        boss, supplier_id=supplier.pk, lines=[(part.product_id, 10, Decimal("4"))]
    )
    with pytest.raises(BusinessRuleViolation):
        procurement.create_receipt(
            boss, purchase_order_id=order.pk, exchange_rate=Decimal("1")
        )  # pas encore envoyée
    procurement.send_order(boss, order_id=order.pk)
    sent = PurchaseOrder.objects.get(pk=order.pk)
    assert (
        sent.number.startswith("BCF-")
        and sent.pdf.mime_type == "application/pdf"
        and len(sent.pdf.sha256) == 64
    )

    first = procurement.create_receipt(boss, purchase_order_id=order.pk, exchange_rate=Decimal("0.92"))
    line = first.lines.get()
    procurement.set_receipt_line(boss, receipt_id=first.pk, line_id=line.pk, quantity=4)
    procurement.post_receipt(boss, receipt_id=first.pk)
    assert PurchaseOrder.objects.get(pk=order.pk).status == "PARTIALLY_RECEIVED"
    assert inventory.availability_for([part.product_id])[part.product_id].on_hand == 4  # BR-23

    second = procurement.create_receipt(boss, purchase_order_id=order.pk, exchange_rate=Decimal("0.92"))
    assert second.lines.get().quantity == 6  # reste à recevoir
    procurement.set_receipt_line(boss, receipt_id=second.pk, line_id=second.lines.get().pk, quantity=7)
    with pytest.raises(BusinessRuleViolation, match="reste à recevoir"):
        procurement.post_receipt(boss, receipt_id=second.pk)
    procurement.set_receipt_line(boss, receipt_id=second.pk, line_id=second.lines.get().pk, quantity=6)
    procurement.post_receipt(boss, receipt_id=second.pk)
    assert PurchaseOrder.objects.get(pk=order.pk).status == "RECEIVED"
    assert inventory.availability_for([part.product_id])[part.product_id].on_hand == 10
    with pytest.raises(BusinessRuleViolation):
        procurement.cancel_order(boss, order_id=order.pk, reason="Erreur")
    procurement.close_order(boss, order_id=order.pk)
    assert PurchaseOrder.objects.get(pk=order.pk).status == "CLOSED"


def test_partially_received_order_closes_only_with_reason(boss, ref, supplier):
    part = new_part(boss, ref)
    order = procurement.create_order(
        boss, supplier_id=supplier.pk, lines=[(part.product_id, 3, Decimal("4"))]
    )
    procurement.send_order(boss, order_id=order.pk)
    r = procurement.create_receipt(boss, purchase_order_id=order.pk, exchange_rate=Decimal("1"))
    procurement.set_receipt_line(boss, receipt_id=r.pk, line_id=r.lines.get().pk, quantity=1)
    procurement.post_receipt(boss, receipt_id=r.pk)
    with pytest.raises(BusinessRuleViolation, match="reliquat"):
        procurement.close_order(boss, order_id=order.pk, reason=" ")
    procurement.close_order(boss, order_id=order.pk, reason="Fournisseur en rupture")
    assert PurchaseOrder.objects.get(pk=order.pk).status == "CLOSED"


def test_posted_receipt_is_frozen_in_database(boss, ref, supplier):
    part = new_part(boss, ref)
    r = procurement.create_receipt(boss, supplier_id=supplier.pk, exchange_rate=Decimal("1"))
    procurement.set_receipt_line(
        boss, receipt_id=r.pk, product_id=part.product_id, quantity=2, unit_price=Decimal("5")
    )
    procurement.post_receipt(boss, receipt_id=r.pk)
    with pytest.raises(BusinessRuleViolation, match="figée"):
        procurement.set_receipt_line(
            boss, receipt_id=r.pk, product_id=part.product_id, quantity=1, unit_price=Decimal("1")
        )
    # PRC-07, même hors application
    with pytest.raises(IntegrityError), transaction.atomic(), connection.cursor() as cur:
        cur.execute("UPDATE procurement_goodsreceiptline SET quantity = 9 WHERE receipt_id = %s", [r.pk])
    with pytest.raises(IntegrityError), transaction.atomic():
        GoodsReceipt.objects.filter(pk=r.pk).update(supplier_document="X")


def test_stock_can_never_be_negative_even_outside_the_application(boss, ref):
    """Critère du lot 2 : stock négatif impossible, y compris par l'admin (contraintes en base)."""
    part = new_part(boss, ref)
    inventory.adjust_stock(
        boss,
        product_id=part.product_id,
        tracking="BULK",
        delta=2,
        reason="INITIAL",
        comment="Initial",
        unit_cost=Decimal("1"),
    )
    with pytest.raises(BusinessRuleViolation):
        inventory.adjust_stock(
            boss, product_id=part.product_id, tracking="BULK", delta=-3, reason="LOSS", comment="Perte"
        )
    with pytest.raises(IntegrityError), transaction.atomic():
        StockItem.objects.filter(product_id=part.product_id).update(on_hand=-1)
    from django.contrib import admin

    from apps.inventory.models import StockMovement

    for model in (StockItem, StockMovement):
        model_admin = admin.site._registry.get(model)
        assert model_admin is None or not model_admin.has_change_permission(None)


def test_receipt_without_order_needs_cost_visibility(boss, ref, supplier, ctx_for):
    part = new_part(boss, ref)
    preparer = ctx_for(make_staff("prep@example.test", "PREPARATEUR"))
    r = procurement.create_receipt(preparer, supplier_id=supplier.pk, exchange_rate=Decimal("1"))
    with pytest.raises(BusinessRuleViolation, match="prix d'achat"):
        procurement.set_receipt_line(
            preparer, receipt_id=r.pk, product_id=part.product_id, quantity=1, unit_price=Decimal("3")
        )
    commercial = ctx_for(make_staff("com@example.test", "COMMERCIAL"))
    with pytest.raises(PermissionDenied):
        procurement.create_order(commercial, supplier_id=supplier.pk)


def test_order_generated_from_low_stock_alerts(boss, ref, supplier):
    part = new_part(boss, ref)
    other = new_part(boss, ref, title="Bougie")
    for p in (part, other):
        inventory.adjust_stock(
            boss,
            product_id=p.product_id,
            tracking="BULK",
            delta=1,
            reason="INITIAL",
            comment="Initial",
            unit_cost=Decimal("2"),
        )
        inventory.set_minimum(boss, product_id=p.product_id, tracking="BULK", minimum_quantity=4)
    procurement.save_offer(
        boss,
        supplier_id=supplier.pk,
        product_id=part.product_id,
        supplier_reference="OF-1",
        purchase_price=Decimal("3.5"),
        currency="USD",
    )
    order = procurement.order_from_low_stock(boss, supplier_id=supplier.pk)
    line = order.lines.get()  # seule la pièce proposée par ce fournisseur
    assert (
        line.product_id == part.product_id
        and line.quantity_ordered == 7
        and line.supplier_reference == "OF-1"
    )


# --- Achat direct et registre (PRC-08, REG-01) ----------------------------------------------


def test_direct_purchase_of_used_part_registers_it_in_one_transaction(boss, ref):
    part = new_part(boss, ref, title="Alternateur d'occasion", condition="USED", condition_grade="B")
    purchase = procurement.record_direct_purchase(
        boss,
        kind="BUYBACK",
        product_id=part.product_id,
        price=Decimal("80"),
        payment_method="TRANSFER",
        identification="ALT-77",
        seller=SELLER,
    )
    entry = RegisterEntry.objects.get(pk=purchase.register_entry_id)
    assert (
        entry.number == 1
        and entry.seller_name == "Jean Dupont"
        and entry.source == "DIRECT_PURCHASE"
        and entry.identification == "ALT-77"
    )
    assert "X4RTBPFW4" not in entry.seller_identity  # REG-06 : chiffré en base
    from apps.registry import api as registry

    assert registry.entry_identity(entry.pk).document_number == "X4RTBPFW4"
    assert inventory.availability_for([part.product_id])[part.product_id].on_hand == 1
    assert purchase.receipt.status == "POSTED" and purchase.receipt.number.startswith("REC-")


def test_direct_purchase_without_identity_leaves_nothing_behind(boss, ref):
    part = new_part(boss, ref, title="Boîte de vitesses", condition="USED", condition_grade="C")
    with pytest.raises(BusinessRuleViolation, match="pièce d'identité"):
        procurement.record_direct_purchase(
            boss,
            kind="BUYBACK",
            product_id=part.product_id,
            price=Decimal("150"),
            payment_method="CASH",
            identification="BV-1",
            seller={**SELLER, "document_number": ""},
        )
    assert not RegisterEntry.objects.exists() and not GoodsReceipt.objects.exists()
    assert not StockItem.objects.filter(product_id=part.product_id, on_hand__gt=0).exists()


def test_direct_purchase_of_a_vehicle_records_cost_and_vin(boss, ref):
    from apps.vehicles import api as vehicles

    with transaction.atomic():  # la couche de composition crée la fiche puis l'achat, en une opération
        v = vehicles.create_vehicle(
            boss,
            title="Toyota Hilux reprise",
            category_id=ref["vleaf"].pk,
            list_price=Decimal("21000"),
            data={**VEHICLE_DATA, "vin": "JTFDE626000999999", "model_id": ref["model"].pk},
        )
        purchase = procurement.record_direct_purchase(
            boss,
            kind="TRADE_IN",
            product_id=v.product_id,
            price=Decimal("15000"),
            payment_method="TRADE_IN",
            identification="",
            seller=SELLER,
        )
    entry = RegisterEntry.objects.get(pk=purchase.register_entry_id)
    assert entry.identification == "JTFDE626000999999"
    assert vehicles.cost_price(v.product_id) == Decimal("15000")


def test_new_goods_are_not_registered_and_register_numbers_are_continuous(boss, ref, supplier):
    new = new_part(boss, ref)
    r = procurement.create_receipt(boss, supplier_id=supplier.pk, exchange_rate=Decimal("1"))
    procurement.set_receipt_line(
        boss, receipt_id=r.pk, product_id=new.product_id, quantity=3, unit_price=Decimal("5")
    )
    used = new_part(boss, ref, title="Démarreur d'occasion", condition="USED", condition_grade="A")
    procurement.set_receipt_line(
        boss,
        receipt_id=r.pk,
        product_id=used.product_id,
        quantity=1,
        unit_price=Decimal("40"),
        identification="DM-1",
    )
    procurement.post_receipt(boss, receipt_id=r.pk)
    entries = list(RegisterEntry.objects.order_by("number"))
    assert [e.number for e in entries] == [1] and entries[0].product_id == used.product_id
    assert entries[0].seller_name == "Autodis Guyane" and entries[0].price == Decimal("40.00")


def test_supplier_return_issues_stock_and_keeps_the_link(boss, ref, supplier):
    part = new_part(boss, ref)
    r = procurement.create_receipt(boss, supplier_id=supplier.pk, exchange_rate=Decimal("1.1"))
    procurement.set_receipt_line(
        boss, receipt_id=r.pk, product_id=part.product_id, quantity=5, unit_price=Decimal("10")
    )
    procurement.post_receipt(boss, receipt_id=r.pk)
    line = r.lines.get()
    ret = procurement.return_to_supplier(
        boss, receipt_id=r.pk, quantities={line.pk: 2}, reason="Pièces défectueuses"
    )
    assert ret.number.startswith("RFO-") and ret.receipt_id == r.pk
    assert ret.lines.get().unit_cost == Decimal("11.0000")
    assert inventory.availability_for([part.product_id])[part.product_id].on_hand == 3
    with pytest.raises(BusinessRuleViolation, match="au plus 3"):
        procurement.return_to_supplier(boss, receipt_id=r.pk, quantities={line.pk: 4}, reason="Encore")
