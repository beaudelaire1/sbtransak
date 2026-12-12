"""Moteur de taxes (BR-54, D-11).

Taux par catégorie fiscale du produit, réglés par la direction dans Paramètres › TVA et validés par
`apps.core.domain.tax_rates` : `{"rates": {"STANDARD": "0", "REDUCED": "0", "EXEMPT": "0"}}`.
Par défaut tout est à 0, avec la mention d'exonération (Guyane, art. 294 du CGI) sur les documents.
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation

ZERO = Decimal("0")


def rate_for(tax_category: str, parameters: dict | None) -> Decimal:
    rates = (parameters or {}).get("rates") or {}
    try:
        return Decimal(str(rates.get(tax_category, "0")))
    except InvalidOperation:
        return ZERO
