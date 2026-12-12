"""Paramètres de la décision D-11 (fiscalité) : taux de TVA par catégorie fiscale.

Format enregistré dans `DecisionGate(D-11).parameters`, lu par `apps.sales.domain.tax` :
`{"rates": {"STANDARD": "8.50", "REDUCED": "2.10", "EXEMPT": "0"}}`.

Taux normal et taux réduit : décimaux de 0 à 100, deux décimales au plus. Exonéré : toujours 0.
Toute clé inconnue est refusée.
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Any

from apps.core.errors import BusinessRuleViolation

TAX_GATE = "D-11"
EDITABLE_RATES = ("STANDARD", "REDUCED")
FIXED_RATES = {"EXEMPT": Decimal("0")}
RATE_KEYS = EDITABLE_RATES + tuple(FIXED_RATES)
DEFAULT_RATES = {"STANDARD": Decimal("0"), "REDUCED": Decimal("0"), "EXEMPT": Decimal("0")}
LABELS = {"STANDARD": "Taux normal", "REDUCED": "Taux réduit", "EXEMPT": "Exonéré"}
MAX_RATE = Decimal("100")


def _rate(key: str, value: Any) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (str, int, Decimal)):
        raise BusinessRuleViolation("tax_rate_invalid", f"{LABELS[key]} : nombre attendu.", field=key)
    try:
        rate = Decimal(str(value).strip().replace(",", "."))
    except InvalidOperation:
        raise BusinessRuleViolation(
            "tax_rate_invalid", f"{LABELS[key]} : nombre attendu.", field=key
        ) from None
    if not rate.is_finite():
        raise BusinessRuleViolation("tax_rate_invalid", f"{LABELS[key]} : nombre attendu.", field=key)
    if rate < 0 or rate > MAX_RATE:
        raise BusinessRuleViolation(
            "tax_rate_range", f"{LABELS[key]} : taux compris entre 0 et 100 %.", field=key
        )
    if rate.as_tuple().exponent < -2 and rate != rate.quantize(Decimal("0.01")):
        raise BusinessRuleViolation(
            "tax_rate_precision", f"{LABELS[key]} : deux décimales au plus.", field=key
        )
    return rate.quantize(Decimal("0.01"))


def validate_tax_parameters(parameters: Any) -> dict[str, dict[str, str]]:
    """Valide et normalise les paramètres de D-11. Lève `BusinessRuleViolation` sinon.

    Une catégorie absente prend le taux par défaut (0) ; l'exonéré est toujours ramené à 0.
    """
    if not isinstance(parameters, dict):
        raise BusinessRuleViolation("tax_parameters_invalid", "Paramètres de TVA mal formés.")
    unknown = set(parameters) - {"rates"}
    if unknown:
        raise BusinessRuleViolation(
            "tax_parameters_unknown", f"Paramètre inconnu : {', '.join(sorted(unknown))}."
        )
    rates = parameters.get("rates", {})
    if not isinstance(rates, dict):
        raise BusinessRuleViolation("tax_parameters_invalid", "Paramètres de TVA mal formés.")
    unknown = set(rates) - set(RATE_KEYS)
    if unknown:
        raise BusinessRuleViolation(
            "tax_parameters_unknown", f"Catégorie fiscale inconnue : {', '.join(sorted(unknown))}."
        )
    normalized = {key: _rate(key, rates.get(key, DEFAULT_RATES[key])) for key in EDITABLE_RATES}
    normalized.update(FIXED_RATES)
    return {"rates": {key: str(normalized[key]) for key in RATE_KEYS}}


def current_rates(parameters: dict | None) -> dict[str, Decimal]:
    """Taux enregistrés, ou les défauts s'ils sont absents ou illisibles."""
    try:
        rates = validate_tax_parameters(parameters or {})["rates"]
    except BusinessRuleViolation:
        return dict(DEFAULT_RATES)
    return {key: Decimal(value) for key, value in rates.items()}
