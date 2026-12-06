"""Frais d'approche et coût unitaire reçu (SPEC §9.2, PRC-05, PRC-06).

coût_unitaire_reçu = prix_unitaire × taux_de_change + frais_d'approche_répartis / quantité
"""

from __future__ import annotations

from collections.abc import Hashable, Sequence
from dataclasses import dataclass
from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal

from apps.core.errors import BusinessRuleViolation

CENT = Decimal("0.01")
FOUR = Decimal("0.0001")


@dataclass(frozen=True, slots=True)
class CostLine:
    key: Hashable
    quantity: int
    unit_price: Decimal  # en devise de la réception


@dataclass(frozen=True, slots=True)
class Charge:
    amount: Decimal  # en euros
    method: str  # BY_VALUE | BY_QUANTITY


def split(amount: Decimal, weights: Sequence[tuple[Hashable, Decimal]]) -> dict[Hashable, Decimal]:
    """Répartit `amount` au centime près, au prorata des poids (méthode du plus fort reste).
    La somme des parts est exactement égale au montant."""
    total = sum((w for _, w in weights), Decimal("0"))
    if total <= 0:
        raise BusinessRuleViolation(
            "landed_cost_base", "Base de répartition nulle : choisissez la répartition à la quantité."
        )
    cents = int((amount / CENT).to_integral_value(rounding=ROUND_HALF_UP))
    raw = [(k, Decimal(cents) * w / total) for k, w in weights]
    floors = {k: int(v.to_integral_value(rounding=ROUND_DOWN)) for k, v in raw}
    rest = cents - sum(floors.values())
    # Plus forts restes d'abord ; à égalité, l'ordre des lignes.
    order = sorted(range(len(raw)), key=lambda i: (-(raw[i][1] - floors[raw[i][0]]), i))
    for i in order[:rest]:
        floors[raw[i][0]] += 1
    return {k: Decimal(v) * CENT for k, v in floors.items()}


def allocate(
    lines: Sequence[CostLine], charges: Sequence[Charge], exchange_rate: Decimal
) -> dict[Hashable, Decimal]:
    """Frais d'approche répartis par ligne (en euros)."""
    out: dict[Hashable, Decimal] = {line.key: Decimal("0.00") for line in lines}
    if not lines:
        return out
    for charge in charges:
        if charge.method == "BY_QUANTITY":
            weights = [(line.key, Decimal(line.quantity)) for line in lines]
        else:
            weights = [(line.key, line.unit_price * exchange_rate * line.quantity) for line in lines]
        for key, part in split(charge.amount, weights).items():
            out[key] += part
    return out


def unit_cost(unit_price: Decimal, exchange_rate: Decimal, landed: Decimal, quantity: int) -> Decimal:
    if quantity <= 0:
        raise BusinessRuleViolation("quantity", "Quantité invalide.")
    return (unit_price * exchange_rate + landed / quantity).quantize(FOUR, rounding=ROUND_HALF_UP)
