"""Moteur de prix unique (ARCHITECTURE §5.6, CAT-07, CAT-08, BR-01).

prix effectif = prix catalogue − meilleure promotion applicable (pas de cumul).
La grille professionnelle (D-19) est un point d'extension désactivé.

`compute()` calcule en Python, `annotate()` en SQL pour filtrer et trier. Un test vérifie que
les deux donnent le même résultat.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal

from apps.core.money import round_cents

PERCENT = "PERCENT"
AMOUNT = "AMOUNT"


@dataclass(frozen=True, slots=True)
class PromotionRule:
    id: object
    name: str
    kind: str
    value: Decimal


@dataclass(frozen=True, slots=True)
class PriceBreakdown:
    list_price: Decimal
    discount: Decimal
    promotion: PromotionRule | None

    @property
    def effective_price(self) -> Decimal:
        return self.list_price - self.discount

    @property
    def is_discounted(self) -> bool:
        return self.discount > 0


def discount_for(list_price: Decimal, rule: PromotionRule) -> Decimal:
    if rule.kind == PERCENT:
        return round_cents(list_price * rule.value / Decimal(100))
    return min(rule.value, list_price)


def compute(list_price: Decimal, rules: Iterable[PromotionRule]) -> PriceBreakdown:
    """Meilleure promotion pour le client : la plus forte remise. À égalité, la première."""
    best: PromotionRule | None = None
    best_discount = Decimal("0.00")
    for rule in rules:
        d = discount_for(list_price, rule)
        if d > best_discount:
            best, best_discount = rule, d
    return PriceBreakdown(list_price=list_price, discount=best_discount, promotion=best)
