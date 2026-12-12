"""Régimes de TVA : catégorie EN 16931 et motif d'exonération déduits des Paramètres.

Au studio, le régime venait d'une variable de configuration. Ici, il découle de ce que la direction a
réglé dans Paramètres : le taux de la ligne et la mention d'exonération (Paramètres › Ventes). Aucune
mention n'est écrite en dur ailleurs.

- Taux > 0                                   → S (taux normal), sans motif.
- Taux 0 et mention « art. 294 » (Guyane)     → O, VATEX-EU-O (TVA provisoirement non applicable).
- Taux 0 et mention « art. 293 B » (franchise) → E, VATEX-EU-79-C.
- Taux 0, autre mention                       → E, motif en clair (la mention elle-même).

Guadeloupe, Martinique et La Réunion appliquent la TVA : ne pas les confondre avec la Guyane.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal

from apps.einvoicing.domain.codelists import VATEX_REASON_CODES, VATCategory

_ART_294 = re.compile(r"\b294\b")
_ART_293B = re.compile(r"\b293\s*B\b", re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class VatTreatment:
    category: str  # BT-118 / BT-151
    exemption_code: str = ""  # BT-121
    exemption_text: str = ""  # BT-120


REGIMES: dict[str, VatTreatment] = {
    "STANDARD": VatTreatment(VATCategory.STANDARD),
    "DOM_GUYANE_MAYOTTE": VatTreatment(
        VATCategory.OUT_OF_SCOPE, "VATEX-EU-O", "TVA non applicable, art. 294 du CGI"
    ),
    "FRANCHISE": VatTreatment(VATCategory.EXEMPT, "VATEX-EU-79-C", "TVA non applicable, art. 293 B du CGI"),
}


def regime_for(rate: Decimal, exemption_text: str) -> str:
    """Nom du régime appliqué à une ligne : STANDARD, DOM_GUYANE_MAYOTTE, FRANCHISE ou EXEMPT_OTHER."""
    if Decimal(rate) > 0:
        return "STANDARD"
    text = exemption_text or ""
    if _ART_294.search(text):
        return "DOM_GUYANE_MAYOTTE"
    if _ART_293B.search(text):
        return "FRANCHISE"
    return "EXEMPT_OTHER"


def vat_treatment(rate: Decimal, exemption_text: str) -> VatTreatment:
    """Catégorie et motif EN 16931 d'une ligne au taux `rate`, avec la mention réglée en Paramètres."""
    regime = regime_for(rate, exemption_text)
    if regime == "EXEMPT_OTHER":
        text = (exemption_text or "").strip() or VATEX_REASON_CODES["VATEX-EU-O"]
        return VatTreatment(VATCategory.EXEMPT, "", text[:1000])
    treatment = REGIMES[regime]
    if regime != "STANDARD" and exemption_text.strip():
        # La mention réglée par la direction prime sur le libellé type (même article).
        return VatTreatment(treatment.category, treatment.exemption_code, exemption_text.strip()[:1000])
    return treatment
