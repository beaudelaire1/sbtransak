"""Totaux et ventilation de TVA EN 16931 (BT-106 à BT-121) d'un document figé.

Seule source des montants écrits dans le XML. Les lignes sont regroupées par couple
(catégorie, taux, motif). Le montant de TVA de chaque groupe est la somme des TVA de ligne déjà
arrondies : c'est le montant imprimé sur la facture, et le XML doit dire la même chose que le PDF.

- BT-106 : somme des montants nets de ligne        - BT-109 : total HT (BT-106 − BT-107 + BT-108)
- BT-110 : total TVA                               - BT-112 : total TTC
- BT-113 : montant déjà payé (acomptes déduits)    - BT-115 : net à payer
- BG-23  : BT-116 base, BT-117 TVA, BT-118 catégorie, BT-119 taux, BT-120 / BT-121 motif.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

from apps.einvoicing.domain.document import EInvoice, EInvoiceLine
from apps.einvoicing.domain.legal import vat_treatment

TWO_PLACES = Decimal("0.01")
ZERO = Decimal("0")


def q2(value: Decimal) -> Decimal:
    """Arrondi au centime, demi supérieur (règle EN 16931)."""
    return Decimal(value).quantize(TWO_PLACES, rounding=ROUND_HALF_UP)


@dataclass(frozen=True, slots=True)
class VATBreakdownLine:
    category_code: str  # BT-118
    rate_percent: Decimal  # BT-119
    taxable_amount: Decimal  # BT-116
    tax_amount: Decimal  # BT-117
    exemption_reason_code: str = ""  # BT-121
    exemption_reason_text: str = ""  # BT-120


@dataclass(frozen=True, slots=True)
class InvoiceTotals:
    line_net_total: Decimal  # BT-106
    allowance_total: Decimal  # BT-107
    charge_total: Decimal  # BT-108
    tax_basis_total: Decimal  # BT-109
    tax_total: Decimal  # BT-110
    grand_total: Decimal  # BT-112
    paid_amount: Decimal  # BT-113
    rounding_amount: Decimal  # BT-114
    payable_amount: Decimal  # BT-115
    breakdown: list[VATBreakdownLine] = field(default_factory=list)


def line_category(line: EInvoiceLine, exemption_text: str) -> tuple[str, str, str]:
    t = vat_treatment(line.tax_rate, exemption_text)
    return t.category, t.exemption_code, t.exemption_text


def compute_vat_breakdown(doc: EInvoice) -> InvoiceTotals:
    buckets: dict[tuple[str, Decimal, str, str], dict[str, Decimal]] = {}
    line_net_total = ZERO
    for line in doc.lines:
        category, code, text = line_category(line, doc.tax_exemption_text)
        rate = q2(line.tax_rate)
        net = q2(line.net_amount)
        line_net_total += net
        bucket = buckets.setdefault((category, rate, code, text), {"taxable": ZERO, "tax": ZERO})
        bucket["taxable"] += net
        bucket["tax"] += q2(line.tax_amount)
    breakdown = [
        VATBreakdownLine(
            category_code=category,
            rate_percent=rate,
            taxable_amount=q2(b["taxable"]),
            tax_amount=q2(b["tax"]),
            exemption_reason_code=code,
            exemption_reason_text=text,
        )
        for (category, rate, code, text), b in sorted(buckets.items(), key=lambda kv: (kv[0][0], kv[0][1]))
    ]
    tax_basis_total = q2(line_net_total)
    tax_total = q2(sum((b.tax_amount for b in breakdown), ZERO))
    grand_total = q2(tax_basis_total + tax_total)
    paid = q2(doc.prepaid_amount)
    return InvoiceTotals(
        line_net_total=q2(line_net_total),
        allowance_total=ZERO,
        charge_total=ZERO,
        tax_basis_total=tax_basis_total,
        tax_total=tax_total,
        grand_total=grand_total,
        paid_amount=paid,
        rounding_amount=ZERO,
        payable_amount=q2(grand_total - paid),
        breakdown=breakdown,
    )
