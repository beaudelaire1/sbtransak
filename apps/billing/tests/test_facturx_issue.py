"""Émission en Factur-X : XML joint avant l'empreinte, conformité, échec sans numéro consommé, catégorie O."""

import hashlib
from decimal import Decimal
from unittest import mock

import pytest
from lxml import etree

from apps.billing import api as billing
from apps.billing.models import Invoice
from apps.billing.tests.fixtures import (
    configure_billing,
    confirmed_order,
    deliver_all,
    person,
    reference,
    stocked_part,
)
from apps.core import api as core
from apps.core.errors import BusinessRuleViolation
from apps.core.files import read_file
from apps.core.models import NumberSequence
from apps.einvoicing import api as einvoicing
from conftest import make_staff

pytestmark = pytest.mark.django_db
NS = {
    "rsm": "urn:un:unece:uncefact:data:standard:CrossIndustryInvoice:100",
    "ram": "urn:un:unece:uncefact:data:standard:ReusableAggregateBusinessInformationEntity:100",
}


@pytest.fixture
def boss(ctx_for):
    return ctx_for(make_staff("dir@example.test", "DIRECTION"))


@pytest.fixture
def world(boss):
    ref = reference(boss)
    configure_billing(boss)
    return {"part": stocked_part(boss, ref), "customer": person(boss)}


def delivered_draft(boss, world, qty=2):
    order = confirmed_order(boss, world["customer"], [(world["part"].product_id, qty)])
    deliver_all(boss, order.id)
    return billing.prepare_invoice(boss, order_id=order.id)


def test_issued_invoice_is_facturx_and_hash_covers_final_file(boss, world):
    with mock.patch("requests.Session.request") as network:
        invoice = billing.issue_invoice(boss, invoice_id=delivered_draft(boss, world).pk)
    network.assert_not_called()  # aucune plateforme configurée : aucun appel réseau
    content = read_file(invoice.pdf)
    assert hashlib.sha256(content).hexdigest() == invoice.pdf_sha256 == invoice.pdf.sha256
    xml = einvoicing.extract_facturx_xml(content)
    assert xml is not None
    root = etree.fromstring(xml)
    assert root.find(".//rsm:ExchangedDocument/ram:ID", NS).text == invoice.number
    report = einvoicing.check_invoice(content, f"{invoice.number}.pdf")
    assert report.format_detected == "facturx_pdf"
    assert report.is_conformant, [(c.code, c.detail) for c in report.checks if c.status == "fail"]
    view = einvoicing.einvoice(invoice.pk)
    assert view.state == "ISSUED" and view.chain_intact and len(view.events) == 1


def test_zero_rate_with_article_294_is_category_o_vatex(boss, world):
    assert "294" in core.sales_settings().tax_exemption_text
    invoice = billing.issue_invoice(boss, invoice_id=delivered_draft(boss, world).pk)
    root = etree.fromstring(einvoicing.extract_facturx_xml(read_file(invoice.pdf)))
    tax = root.find(".//ram:ApplicableHeaderTradeSettlement/ram:ApplicableTradeTax", NS)
    assert tax.find("ram:CategoryCode", NS).text == "O"
    assert tax.find("ram:ExemptionReasonCode", NS).text == "VATEX-EU-O"
    assert tax.find("ram:ExemptionReason", NS).text == core.sales_settings().tax_exemption_text
    assert tax.find("ram:RateApplicablePercent", NS) is None


def test_standard_rate_from_settings_is_category_s(boss, world):
    core.update_tax_rates(
        boss, expected_version=core.tax_rates().version, standard=Decimal("8.50"), reduced=Decimal("2.10")
    )
    invoice = billing.issue_invoice(boss, invoice_id=delivered_draft(boss, world).pk)
    assert invoice.tax_total > 0
    root = etree.fromstring(einvoicing.extract_facturx_xml(read_file(invoice.pdf)))
    tax = root.find(".//ram:ApplicableHeaderTradeSettlement/ram:ApplicableTradeTax", NS)
    assert tax.find("ram:CategoryCode", NS).text == "S"
    assert tax.find("ram:RateApplicablePercent", NS).text == "8.50"
    assert Decimal(tax.find("ram:CalculatedAmount", NS).text) == invoice.tax_total


def test_facturx_failure_cancels_issue_without_consuming_a_number(boss, world):
    draft = delivered_draft(boss, world)
    with (
        mock.patch(
            "apps.einvoicing.services.issuance.embed_facturx",
            side_effect=RuntimeError("pikepdf indisponible"),
        ),
        pytest.raises(RuntimeError),
    ):
        billing.issue_invoice(boss, invoice_id=draft.pk)
    draft.refresh_from_db()
    assert (draft.status, draft.number, draft.pdf_id) == ("DRAFT", None, None)
    assert not NumberSequence.objects.filter(key="invoice.INVOICE", next_value__gt=1).exists()
    assert einvoicing.einvoice(draft.pk) is None
    issued = billing.issue_invoice(boss, invoice_id=draft.pk)
    assert issued.number.endswith("-00001")


def test_inconsistent_document_is_a_clear_business_error(boss, world):
    draft = delivered_draft(boss, world)
    with (
        mock.patch(
            "apps.einvoicing.services.issuance.build_cii_xml",
            side_effect=einvoicing.EInvoiceError("Totaux incohérents"),
        ),
        pytest.raises(BusinessRuleViolation) as exc,
    ):
        billing.issue_invoice(boss, invoice_id=draft.pk)
    assert exc.value.code == "facturx_invalid"
    assert "Totaux incohérents" in exc.value.message
    assert Invoice.objects.get(pk=draft.pk).number is None


def test_deposit_and_credit_note_type_codes(boss, world):
    invoice = billing.issue_invoice(boss, invoice_id=delivered_draft(boss, world).pk)
    line = invoice.lines.get()
    note = billing.prepare_credit_note(boss, invoice_id=invoice.pk, reason="Geste", quantities={line.pk: 1})
    note = billing.issue_invoice(boss, invoice_id=note.pk)
    root = etree.fromstring(einvoicing.extract_facturx_xml(read_file(note.pdf)))
    assert root.find(".//rsm:ExchangedDocument/ram:TypeCode", NS).text == "381"
    ref = root.find(".//ram:InvoiceReferencedDocument/ram:IssuerAssignedID", NS)
    assert ref.text == invoice.number
    assert einvoicing.check_invoice(read_file(note.pdf)).is_conformant
