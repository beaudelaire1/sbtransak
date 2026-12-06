"""Calcul d'une ligne de devis, de commande ou de facture (SPEC §9.1, BR-04).

brut = quantité × prix unitaire ; remise = brut × taux (pourcentage) ou montant ;
net = arrondi(brut − remise) ; taxe = arrondi(net × taux de taxe) ; total = net + taxe.
Arrondi au centime, demi supérieur. Les totaux d'un document sont des sommes de lignes arrondies.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal

from apps.core.errors import BusinessRuleViolation
from apps.core.money import round_cents

PERCENT = "PERCENT"
AMOUNT = "AMOUNT"
ZERO = Decimal("0.00")


@dataclass(frozen=True, slots=True)
class LineAmounts:
    gross: Decimal
    discount: Decimal
    net: Decimal
    tax: Decimal
    total: Decimal

    @property
    def discount_percent(self) -> Decimal:
        return (self.discount * 100 / self.gross).quantize(Decimal("0.01")) if self.gross else ZERO


def compute_line(
    quantity: int,
    unit_price: Decimal,
    discount_kind: str = "",
    discount_value: Decimal = ZERO,
    tax_rate: Decimal = ZERO,
) -> LineAmounts:
    if quantity <= 0:
        raise BusinessRuleViolation("quantity", "La quantité est positive.", field="quantity")
    if unit_price < 0:
        raise BusinessRuleViolation(
            "unit_price", "Le prix unitaire ne peut pas être négatif.", field="unit_price"
        )
    discount_value = discount_value or ZERO
    if discount_value < 0:
        raise BusinessRuleViolation("discount", "Une remise est positive.", field="discount_value")
    gross = unit_price * quantity
    if not discount_kind or discount_value == 0:
        discount = ZERO
    elif discount_kind == PERCENT:
        if discount_value > 100:
            raise BusinessRuleViolation(
                "discount", "Une remise ne dépasse pas 100 %.", field="discount_value"
            )
        discount = gross * discount_value / Decimal(100)
    elif discount_kind == AMOUNT:
        discount = discount_value
    else:
        raise BusinessRuleViolation("discount", "Type de remise inconnu.", field="discount_kind")
    net = round_cents(gross - discount)
    if net < 0:
        raise BusinessRuleViolation(
            "discount", "La remise rendrait la ligne négative (BR-04).", field="discount_value"
        )
    discount = round_cents(gross) - net
    tax = round_cents(net * (tax_rate or ZERO) / Decimal(100))
    return LineAmounts(gross=round_cents(gross), discount=discount, net=net, tax=tax, total=net + tax)


@dataclass(frozen=True, slots=True)
class Totals:
    subtotal: Decimal  # somme des bruts
    discount: Decimal
    net: Decimal
    tax: Decimal
    total: Decimal


def totals(lines: Iterable[LineAmounts]) -> Totals:
    lines = list(lines)
    return Totals(
        subtotal=sum((x.gross for x in lines), ZERO),
        discount=sum((x.discount for x in lines), ZERO),
        net=sum((x.net for x in lines), ZERO),
        tax=sum((x.tax for x in lines), ZERO),
        total=sum((x.total for x in lines), ZERO),
    )
