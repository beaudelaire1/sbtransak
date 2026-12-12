"""XML CII EN 16931 (repris de test_cii_builder du studio, adapté au document figé)."""

from dataclasses import replace
from datetime import date
from decimal import Decimal as D

import pytest
from lxml import etree

from apps.einvoicing.builders.cii import FACTURX_PROFILES, NS, EInvoiceError, build_cii_xml
from apps.einvoicing.tests.documents import ART_294, BUYER_COMPANY, SELLER, document, line


def parse(doc, **kw):
    return etree.fromstring(build_cii_xml(doc, **kw))


def text(root, path):
    found = root.find(path, NS)
    return None if found is None else found.text


def test_header_profile_number_type_and_dates():
    root = parse(document())
    assert etree.QName(root).localname == "CrossIndustryInvoice"
    guideline = ".//rsm:ExchangedDocumentContext/ram:GuidelineSpecifiedDocumentContextParameter/ram:ID"
    assert text(root, guideline) == FACTURX_PROFILES["EN16931"]
    assert text(root, ".//rsm:ExchangedDocument/ram:ID") == "FAC-2026-00001"
    assert text(root, ".//rsm:ExchangedDocument/ram:TypeCode") == "380"
    assert text(root, ".//ram:IssueDateTime/udt:DateTimeString") == "20261212"
    assert text(root, ".//ram:DueDateDateTime/udt:DateTimeString") == "20270111"


def test_seller_identifiers_and_address():
    root = parse(document())
    seller = root.find(".//ram:SellerTradeParty", NS)
    assert seller.find("ram:GlobalID", NS).get("schemeID") == "0009"
    assert text(seller, "ram:GlobalID") == "13240241300018"
    assert text(seller, "ram:SpecifiedLegalOrganization/ram:ID") == "132402413"
    assert text(seller, "ram:SpecifiedLegalOrganization/ram:TradingBusinessName") == "SB Transak Guyane"
    assert text(seller, "ram:PostalTradeAddress/ram:PostcodeCode") == "93000"
    assert text(seller, "ram:PostalTradeAddress/ram:CityName") == "Bobigny"
    assert text(seller, "ram:PostalTradeAddress/ram:CountryID") == "FR"


def test_guyane_zero_rate_is_category_o_with_reason_text_and_vatex_code():
    root = parse(document())
    tax = root.find(".//ram:ApplicableHeaderTradeSettlement/ram:ApplicableTradeTax", NS)
    assert text(tax, "ram:CategoryCode") == "O"
    assert text(tax, "ram:ExemptionReason") == ART_294
    assert text(tax, "ram:ExemptionReasonCode") == "VATEX-EU-O"
    assert tax.find("ram:RateApplicablePercent", NS) is None  # BR-O-5
    for line_tax in root.findall(".//ram:SpecifiedLineTradeSettlement/ram:ApplicableTradeTax", NS):
        assert text(line_tax, "ram:CategoryCode") == "O"
        assert line_tax.find("ram:RateApplicablePercent", NS) is None
        assert line_tax.find("ram:ExemptionReason", NS) is None


def test_out_of_scope_invoice_carries_no_vat_number():
    root = parse(document(buyer=BUYER_COMPANY, seller=replace(SELLER, vat_number="FR44732829320")))
    assert root.find(".//ram:SpecifiedTaxRegistration", NS) is None  # BR-O-2 à BR-O-4


def test_standard_rate_keeps_rate_and_vat_number():
    doc = document(
        line("100.00", rate="8.50", tax="8.50"), seller=replace(SELLER, vat_number="FR44732829320")
    )
    root = parse(doc)
    tax = root.find(".//ram:ApplicableHeaderTradeSettlement/ram:ApplicableTradeTax", NS)
    assert text(tax, "ram:CategoryCode") == "S"
    assert text(tax, "ram:RateApplicablePercent") == "8.50"
    assert tax.find("ram:ExemptionReasonCode", NS) is None
    assert text(root, ".//ram:SellerTradeParty/ram:SpecifiedTaxRegistration/ram:ID") == "FR44732829320"


def test_totals_prepaid_and_line_allowance():
    root = parse(document(prepaid="5000"))
    summary = root.find(".//ram:SpecifiedTradeSettlementHeaderMonetarySummation", NS)
    assert text(summary, "ram:LineTotalAmount") == "29004.80"
    assert text(summary, "ram:TaxTotalAmount") == "0.00"
    assert summary.find("ram:TaxTotalAmount", NS).get("currencyID") == "EUR"
    assert text(summary, "ram:GrandTotalAmount") == "29004.80"
    assert text(summary, "ram:TotalPrepaidAmount") == "5000.00"
    assert text(summary, "ram:DuePayableAmount") == "24004.80"
    lines = root.findall(".//ram:IncludedSupplyChainTradeLineItem", NS)
    assert len(lines) == 2
    second = lines[1]
    assert text(second, ".//ram:BilledQuantity") == "2.0000"
    assert text(second, ".//ram:NetPriceProductTradePrice/ram:ChargeAmount") == "54.90"
    assert text(second, ".//ram:SpecifiedTradeAllowanceCharge/ram:ActualAmount") == "5.00"
    assert (
        text(second, ".//ram:SpecifiedTradeSettlementLineMonetarySummation/ram:LineTotalAmount") == "104.80"
    )


def test_credit_note_references_original_invoice():
    doc = document(
        type_code="381",
        number="AV-2026-00001",
        preceding_invoice_number="FAC-2026-00001",
        preceding_invoice_date=date(2026, 12, 1),
    )
    root = parse(doc)
    assert text(root, ".//rsm:ExchangedDocument/ram:TypeCode") == "381"
    assert text(root, ".//ram:InvoiceReferencedDocument/ram:IssuerAssignedID") == "FAC-2026-00001"
    assert (
        text(root, ".//ram:InvoiceReferencedDocument/ram:FormattedIssueDateTime/qdt:DateTimeString")
        == "20261201"
    )


def test_deposit_invoice_type_code():
    assert text(parse(document(type_code="386")), ".//rsm:ExchangedDocument/ram:TypeCode") == "386"


def test_totals_must_match_printed_invoice():
    with pytest.raises(EInvoiceError, match="Totaux incohérents"):
        build_cii_xml(document(grand_total=D("1.00")))


def test_incomplete_document_is_refused():
    with pytest.raises(EInvoiceError, match="numéro"):
        build_cii_xml(document(number=""))


def test_out_of_scope_cannot_mix_with_other_rates():
    doc = document(line("100.00"), line("100.00", rate="8.50", tax="8.50"))
    with pytest.raises(EInvoiceError, match="catégorie O"):
        build_cii_xml(doc)


def test_unknown_profile_is_refused():
    with pytest.raises(EInvoiceError):
        build_cii_xml(document(), profile="FANTAISIE")


def test_xml_is_deterministic():
    doc = document()
    assert build_cii_xml(doc) == build_cii_xml(doc)
