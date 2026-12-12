"""Documents figés de test (aucune dépendance à la facturation)."""

from __future__ import annotations

import uuid
from dataclasses import replace
from datetime import date
from decimal import Decimal as D

from apps.einvoicing.domain.document import EInvoice, EInvoiceLine, PostalAddress, TradeParty

ART_294 = "TVA non applicable, art. 294 du CGI."

SELLER = TradeParty(
    name="SB TRANSAK",
    trade_name="SB Transak Guyane",
    siret="13240241300018",
    email="contact@example.test",
    address=PostalAddress.from_lines(["Lot A65, 8 avenue Henri Barbusse", "93000 Bobigny"]),
)
BUYER_PERSON = TradeParty(
    name="Léa Martin",
    email="lea@example.test",
    address=PostalAddress.from_lines(["12 rue Lallouette", "97300 Cayenne", "France"]),
)
BUYER_COMPANY = TradeParty(
    name="Garage Cayenne Auto",
    siret="73282932000074",
    vat_number="FR44732829320",
    address=PostalAddress.from_lines(["ZI Collery", "97300 Cayenne"]),
)


def line(net="100.00", *, qty="1", price=None, discount="0", rate="0", tax="0.00", desc="Pièce", ref="P-1"):
    price = price or net
    return EInvoiceLine(
        description=desc,
        seller_reference=ref,
        quantity=D(qty),
        unit_price=D(price),
        discount_amount=D(discount),
        net_amount=D(net),
        tax_rate=D(rate),
        tax_amount=D(tax),
    )


def document(*lines, buyer=BUYER_PERSON, type_code="380", exemption=ART_294, prepaid="0", **kw) -> EInvoice:
    lines = lines or (
        line("28900.00", desc="Toyota Hilux 2021", ref="VH-1"),
        line("104.80", qty="2", price="54.90", discount="5.00"),
    )
    tax = sum((x.tax_amount for x in lines), D("0"))
    total = sum((x.net_amount for x in lines), D("0")) + tax
    base = EInvoice(
        invoice_id=uuid.uuid4(),
        number="FAC-2026-00001",
        type_code=type_code,
        issue_date=date(2026, 12, 12),
        due_date=date(2027, 1, 11),
        seller=SELLER,
        buyer=buyer,
        lines=tuple(lines),
        tax_total=tax,
        grand_total=total,
        prepaid_amount=D(prepaid),
        payment_terms="Paiement à réception de facture.",
        tax_exemption_text=exemption,
        notes=("Paiement à réception de facture.", exemption),
        order_reference="CMD-2026-00042",
    )
    return replace(base, **kw)
