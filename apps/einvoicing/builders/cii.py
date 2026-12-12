"""XML UN/CEFACT CII (Cross Industry Invoice), profil Factur-X EN 16931 par défaut.

Repris du constructeur du studio et adapté au document figé `EInvoice`. Les termes métier (BT-*) de la
norme EN 16931 sont indiqués en commentaire. L'ordre des éléments suit les séquences du schéma CII :
une permutation fait rejeter le fichier par les plateformes.

Corrections par rapport au studio :
- BT-120 (`ExemptionReason`) porte le motif en clair et BT-121 (`ExemptionReasonCode`) le code VATEX ;
- aucun motif d'exonération au niveau des lignes (BT-120 n'existe qu'au niveau du document) ;
- catégorie O : ni taux (BR-O-5, BR-O-9), ni numéro de TVA du vendeur ou de l'acheteur (BR-O-2 à BR-O-4) ;
- avoir (381) : référence à la facture d'origine (BT-25, BT-26) ;
- remise de ligne exprimée en remise de ligne (BG-27) et non dans le prix.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from lxml import etree

from apps.einvoicing.domain.codelists import VATCategory
from apps.einvoicing.domain.document import EInvoice, EInvoiceLine, TradeParty
from apps.einvoicing.domain.taxation import ZERO, InvoiceTotals, compute_vat_breakdown, line_category, q2

FACTURX_PROFILES = {
    "MINIMUM": "urn:factur-x.eu:1p0:minimum",
    "BASIC_WL": "urn:factur-x.eu:1p0:basicwl",
    "BASIC": "urn:cen.eu:en16931:2017#compliant#urn:factur-x.eu:1p0:basic",
    "EN16931": "urn:cen.eu:en16931:2017",
    "EXTENDED": "urn:cen.eu:en16931:2017#conformant#urn:factur-x.eu:1p0:extended",
}
DEFAULT_PROFILE = "EN16931"

NS = {
    "rsm": "urn:un:unece:uncefact:data:standard:CrossIndustryInvoice:100",
    "ram": "urn:un:unece:uncefact:data:standard:ReusableAggregateBusinessInformationEntity:100",
    "udt": "urn:un:unece:uncefact:data:standard:UnqualifiedDataType:100",
    "qdt": "urn:un:unece:uncefact:data:standard:QualifiedDataType:100",
    "xsi": "http://www.w3.org/2001/XMLSchema-instance",
}
EXEMPT_CATEGORIES = {"E", "K", "AE", "G", "O"}


class EInvoiceError(ValueError):
    """Le document ne peut pas produire une facture électronique cohérente."""


def profile_urn(profile: str | None = None) -> str:
    key = (profile or DEFAULT_PROFILE).upper()
    if key not in FACTURX_PROFILES:
        raise EInvoiceError(f"Profil Factur-X inconnu : {profile}")
    return FACTURX_PROFILES[key]


def _q(tag: str) -> str:
    prefix, local = tag.split(":", 1)
    return f"{{{NS[prefix]}}}{local}"


def _sub(parent, tag: str, text: str | None = None, **attrs) -> etree._Element:
    el = etree.SubElement(parent, _q(tag), **{k: str(v) for k, v in attrs.items() if v is not None})
    if text is not None:
        el.text = str(text)
    return el


def _amount(value: Decimal) -> str:
    return f"{q2(value):.2f}"


def _date(value: date) -> str:
    return value.strftime("%Y%m%d")


def _quantity(value: Decimal) -> str:
    return f"{Decimal(value):.4f}"


def _date_element(parent, tag: str, value: date) -> None:
    holder = _sub(parent, tag)
    _sub(holder, "udt:DateTimeString", _date(value), format="102")


def check_document(doc: EInvoice, totals: InvoiceTotals) -> None:
    """Refuse un document incomplet ou dont les totaux diffèrent de ceux imprimés."""
    missing = [
        label
        for label, value in (
            ("numéro (BT-1)", doc.number),
            ("raison sociale du vendeur (BT-27)", doc.seller.name),
            ("nom de l'acheteur (BT-44)", doc.buyer.name),
        )
        if not value
    ]
    if not doc.lines:
        missing.append("lignes (BG-25)")
    if missing:
        raise EInvoiceError("Facture électronique incomplète : " + ", ".join(missing) + ".")
    if totals.tax_total != q2(doc.tax_total) or totals.grand_total != q2(doc.grand_total):
        raise EInvoiceError(
            f"Totaux incohérents : TVA {totals.tax_total} / {q2(doc.tax_total)}, "
            f"TTC {totals.grand_total} / {q2(doc.grand_total)}."
        )
    categories = {b.category_code for b in totals.breakdown}
    if VATCategory.OUT_OF_SCOPE in categories and len(categories) > 1:
        # BR-O-11 à BR-O-14 : une facture hors champ ne mélange pas d'autres catégories.
        raise EInvoiceError("Une facture hors champ de TVA (catégorie O) ne peut pas porter d'autre taux.")


def build_cii_xml(doc: EInvoice, *, profile: str | None = None) -> bytes:
    """XML CII (UTF-8) du document. Lève `EInvoiceError` si le document est incohérent."""
    totals = compute_vat_breakdown(doc)
    check_document(doc, totals)
    out_of_scope = any(b.category_code == VATCategory.OUT_OF_SCOPE for b in totals.breakdown)

    nsmap = {"rsm": NS["rsm"], "ram": NS["ram"], "udt": NS["udt"], "qdt": NS["qdt"]}
    root = etree.Element(_q("rsm:CrossIndustryInvoice"), nsmap=nsmap)

    # BG-2 : contexte (BT-23 processus, BT-24 profil)
    context = _sub(root, "rsm:ExchangedDocumentContext")
    _sub(_sub(context, "ram:BusinessProcessSpecifiedDocumentContextParameter"), "ram:ID", "A1")
    _sub(_sub(context, "ram:GuidelineSpecifiedDocumentContextParameter"), "ram:ID", profile_urn(profile))

    # En-tête : BT-1 numéro, BT-3 type, BT-2 date, BT-22 notes
    header = _sub(root, "rsm:ExchangedDocument")
    _sub(header, "ram:ID", doc.number)
    _sub(header, "ram:TypeCode", doc.type_code)
    _date_element(header, "ram:IssueDateTime", doc.issue_date)
    for note in doc.notes:
        if note.strip():
            _sub(_sub(header, "ram:IncludedNote"), "ram:Content", note.strip()[:1000])

    transaction = _sub(root, "rsm:SupplyChainTradeTransaction")
    for index, line in enumerate(doc.lines, start=1):
        _build_line(transaction, index, line, doc.tax_exemption_text)

    # Accord : vendeur, acheteur, références
    agreement = _sub(transaction, "ram:ApplicableHeaderTradeAgreement")
    _build_party(_sub(agreement, "ram:SellerTradeParty"), doc.seller, with_vat=not out_of_scope)
    _build_party(_sub(agreement, "ram:BuyerTradeParty"), doc.buyer, with_vat=not out_of_scope)
    if doc.order_reference:
        _sub(
            _sub(agreement, "ram:SellerOrderReferencedDocument"), "ram:IssuerAssignedID", doc.order_reference
        )

    # Livraison : BT-72 (date d'émission à défaut de date de livraison distincte)
    delivery = _sub(transaction, "ram:ApplicableHeaderTradeDelivery")
    _date_element(
        _sub(delivery, "ram:ActualDeliverySupplyChainEvent"), "ram:OccurrenceDateTime", doc.issue_date
    )

    # Règlement : devise, ventilation de TVA, conditions, totaux
    settlement = _sub(transaction, "ram:ApplicableHeaderTradeSettlement")
    _sub(settlement, "ram:InvoiceCurrencyCode", doc.currency)  # BT-5
    for breakdown in totals.breakdown:
        _build_tax_breakdown(settlement, breakdown)
    if doc.payment_terms or doc.due_date or totals.payable_amount > 0:
        # BR-CO-25 : un montant dû positif impose une échéance ou des conditions de paiement.
        terms = _sub(settlement, "ram:SpecifiedTradePaymentTerms")
        _sub(terms, "ram:Description", (doc.payment_terms or "Paiement à réception de facture.")[:1000])
        if doc.due_date:
            _date_element(terms, "ram:DueDateDateTime", doc.due_date)

    summary = _sub(settlement, "ram:SpecifiedTradeSettlementHeaderMonetarySummation")
    _sub(summary, "ram:LineTotalAmount", _amount(totals.line_net_total))  # BT-106
    _sub(summary, "ram:TaxBasisTotalAmount", _amount(totals.tax_basis_total))  # BT-109
    _sub(summary, "ram:TaxTotalAmount", _amount(totals.tax_total), currencyID=doc.currency)  # BT-110
    _sub(summary, "ram:GrandTotalAmount", _amount(totals.grand_total))  # BT-112
    _sub(summary, "ram:TotalPrepaidAmount", _amount(totals.paid_amount))  # BT-113
    _sub(summary, "ram:DuePayableAmount", _amount(totals.payable_amount))  # BT-115

    if doc.preceding_invoice_number:  # BG-3 : facture d'origine d'un avoir
        ref = _sub(settlement, "ram:InvoiceReferencedDocument")
        _sub(ref, "ram:IssuerAssignedID", doc.preceding_invoice_number)  # BT-25
        if doc.preceding_invoice_date:
            holder = _sub(ref, "ram:FormattedIssueDateTime")
            _sub(holder, "qdt:DateTimeString", _date(doc.preceding_invoice_date), format="102")  # BT-26

    return etree.tostring(root, xml_declaration=True, encoding="UTF-8", pretty_print=True)


def _build_party(element, party: TradeParty, *, with_vat: bool) -> None:
    """TradeParty : ID → GlobalID → Name → SpecifiedLegalOrganization → PostalTradeAddress
    → URIUniversalCommunication → SpecifiedTaxRegistration (ordre du schéma)."""
    if party.siret:
        _sub(element, "ram:GlobalID", party.siret, schemeID="0009")  # BT-29 / BT-46 (SIRET)
    _sub(element, "ram:Name", party.name)  # BT-27 / BT-44
    if party.siren:
        legal = _sub(element, "ram:SpecifiedLegalOrganization")
        _sub(legal, "ram:ID", party.siren, schemeID="0002")  # BT-30 / BT-47 (SIREN)
        if party.trade_name and party.trade_name != party.name:
            _sub(legal, "ram:TradingBusinessName", party.trade_name)  # BT-28
    address = _sub(element, "ram:PostalTradeAddress")
    a = party.address
    if a.postcode:
        _sub(address, "ram:PostcodeCode", a.postcode)  # BT-38 / BT-53
    if a.line_one:
        _sub(address, "ram:LineOne", a.line_one)  # BT-35 / BT-50
    if a.line_two:
        _sub(address, "ram:LineTwo", a.line_two)  # BT-36 / BT-51
    if a.city:
        _sub(address, "ram:CityName", a.city)  # BT-37 / BT-52
    _sub(address, "ram:CountryID", (a.country_code or "FR")[:2])  # BT-40 / BT-55
    if party.email:
        _sub(_sub(element, "ram:URIUniversalCommunication"), "ram:URIID", party.email, schemeID="EM")
    if with_vat and party.vat_number:
        _sub(_sub(element, "ram:SpecifiedTaxRegistration"), "ram:ID", party.vat_number, schemeID="VA")


def _build_line(parent, line_id: int, line: EInvoiceLine, exemption_text: str) -> None:
    item = _sub(parent, "ram:IncludedSupplyChainTradeLineItem")
    _sub(_sub(item, "ram:AssociatedDocumentLineDocument"), "ram:LineID", str(line_id))  # BT-126
    product = _sub(item, "ram:SpecifiedTradeProduct")
    if line.seller_reference:
        _sub(product, "ram:SellerAssignedID", line.seller_reference)  # BT-155
    _sub(product, "ram:Name", (line.description or "Article")[:500])  # BT-153

    agreement = _sub(item, "ram:SpecifiedLineTradeAgreement")
    _sub(
        _sub(agreement, "ram:NetPriceProductTradePrice"), "ram:ChargeAmount", _amount(line.unit_price)
    )  # BT-146

    delivery = _sub(item, "ram:SpecifiedLineTradeDelivery")
    _sub(delivery, "ram:BilledQuantity", _quantity(line.quantity), unitCode=line.unit_code or "C62")  # BT-129

    settlement = _sub(item, "ram:SpecifiedLineTradeSettlement")
    category, _, _ = line_category(line, exemption_text)
    tax = _sub(settlement, "ram:ApplicableTradeTax")
    _sub(tax, "ram:TypeCode", "VAT")
    _sub(tax, "ram:CategoryCode", category)  # BT-151
    if category != VATCategory.OUT_OF_SCOPE:
        _sub(tax, "ram:RateApplicablePercent", _amount(line.tax_rate))  # BT-152
    if line.discount_amount and line.discount_amount > ZERO:  # BG-27 : remise de ligne
        allowance = _sub(settlement, "ram:SpecifiedTradeAllowanceCharge")
        _sub(_sub(allowance, "ram:ChargeIndicator"), "udt:Indicator", "false")
        _sub(allowance, "ram:ActualAmount", _amount(line.discount_amount))  # BT-136
        _sub(allowance, "ram:Reason", "Remise")  # BT-139
    summation = _sub(settlement, "ram:SpecifiedTradeSettlementLineMonetarySummation")
    _sub(summation, "ram:LineTotalAmount", _amount(line.net_amount))  # BT-131


def _build_tax_breakdown(settlement, line) -> None:
    """BG-23. Ordre du schéma : CalculatedAmount, TypeCode, ExemptionReason, BasisAmount, CategoryCode,
    ExemptionReasonCode, RateApplicablePercent."""
    category = line.category_code
    tax = _sub(settlement, "ram:ApplicableTradeTax")
    _sub(tax, "ram:CalculatedAmount", _amount(line.tax_amount))  # BT-117
    _sub(tax, "ram:TypeCode", "VAT")
    if category in EXEMPT_CATEGORIES and line.exemption_reason_text:
        _sub(tax, "ram:ExemptionReason", line.exemption_reason_text)  # BT-120
    _sub(tax, "ram:BasisAmount", _amount(line.taxable_amount))  # BT-116
    _sub(tax, "ram:CategoryCode", category)  # BT-118
    if category in EXEMPT_CATEGORIES and line.exemption_reason_code:
        _sub(tax, "ram:ExemptionReasonCode", line.exemption_reason_code)  # BT-121
    if category != VATCategory.OUT_OF_SCOPE:
        _sub(tax, "ram:RateApplicablePercent", _amount(line.rate_percent))  # BT-119
