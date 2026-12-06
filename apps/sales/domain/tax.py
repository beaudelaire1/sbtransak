"""Moteur de taxes (BR-54, D-11).

Par défaut (D-11 non tranchée) : TVA à 0 avec mention d'exonération (Guyane, art. 294 du CGI). Une fois la
décision enregistrée, ses paramètres peuvent fixer un taux par catégorie fiscale du produit :
`{"rates": {"STANDARD": "0", "REDUCED": "0", "EXEMPT": "0"}}`.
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
