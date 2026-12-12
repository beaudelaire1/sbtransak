"""Régime de TVA déduit des Paramètres et ventilation EN 16931 (repris de test_legal et test_taxation)."""

from decimal import Decimal as D

import pytest

from apps.einvoicing.domain.document import PostalAddress
from apps.einvoicing.domain.legal import regime_for, vat_treatment
from apps.einvoicing.domain.taxation import compute_vat_breakdown, q2
from apps.einvoicing.tests.documents import ART_294, document, line


@pytest.mark.parametrize(
    ("rate", "text", "regime"),
    [
        ("8.50", ART_294, "STANDARD"),
        ("0", ART_294, "DOM_GUYANE_MAYOTTE"),
        ("0", "TVA non applicable, art. 293 B du CGI", "FRANCHISE"),
        ("0", "Exonération particulière", "EXEMPT_OTHER"),
        ("0", "", "EXEMPT_OTHER"),
    ],
)
def test_regime_follows_rate_and_settings_mention(rate, text, regime):
    assert regime_for(D(rate), text) == regime


def test_guyane_rate_zero_is_out_of_scope_with_vatex_o():
    t = vat_treatment(D("0"), ART_294)
    assert (t.category, t.exemption_code, t.exemption_text) == ("O", "VATEX-EU-O", ART_294.strip())


def test_standard_rate_has_no_exemption():
    t = vat_treatment(D("8.5"), ART_294)
    assert (t.category, t.exemption_code, t.exemption_text) == ("S", "", "")


def test_franchise_and_other_exemptions():
    assert vat_treatment(D("0"), "TVA non applicable, art. 293 B du CGI").exemption_code == "VATEX-EU-79-C"
    other = vat_treatment(D("0"), "Exonération particulière")
    assert (other.category, other.exemption_code, other.exemption_text) == (
        "E",
        "",
        "Exonération particulière",
    )


def test_breakdown_groups_by_category_and_rate():
    doc = document(
        line("100.00", rate="8.50", tax="8.50"),
        line("200.00", rate="8.50", tax="17.00"),
        line("50.00", rate="2.10", tax="1.05"),
    )
    totals = compute_vat_breakdown(doc)
    assert [(b.category_code, b.rate_percent, b.taxable_amount, b.tax_amount) for b in totals.breakdown] == [
        ("S", D("2.10"), D("50.00"), D("1.05")),
        ("S", D("8.50"), D("300.00"), D("25.50")),
    ]
    assert totals.line_net_total == D("350.00")
    assert totals.tax_total == D("26.55")
    assert totals.grand_total == D("376.55")


def test_prepaid_deposits_reduce_amount_due():
    totals = compute_vat_breakdown(document(prepaid="5000"))
    assert totals.grand_total == D("29004.80")
    assert totals.paid_amount == D("5000.00")
    assert totals.payable_amount == D("24004.80")


def test_q2_rounds_half_up():
    assert q2(D("1.005")) == D("1.01")
    assert q2(D("2.675")) == D("2.68")


def test_postal_address_from_frozen_lines():
    a = PostalAddress.from_lines(["Lot A65, 8 avenue Henri Barbusse", "Bât. B", "97300 Cayenne", "France"])
    assert (a.line_one, a.line_two, a.postcode, a.city, a.country_code) == (
        "Lot A65, 8 avenue Henri Barbusse",
        "Bât. B",
        "97300",
        "Cayenne",
        "FR",
    )
