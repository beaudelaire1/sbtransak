"""Argent (ARCHITECTURE.md §5.5, M3).

- `Money` : objet valeur immuable, Decimal uniquement, euro par défaut.
- Arrondi ROUND_HALF_UP au centime, à la ligne. Un total est la somme des
  lignes arrondies, jamais l'arrondi d'une somme.
- Stockage : numeric(12,2) pour les montants, numeric(14,4) pour les coûts unitaires.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from django.db import models

CENT = Decimal("0.01")
DEFAULT_CURRENCY = "EUR"


def to_decimal(value: Decimal | int | str) -> Decimal:
    if isinstance(value, float):
        raise TypeError("Les montants ne sont jamais des float (règle R7).")
    try:
        return Decimal(value)
    except (InvalidOperation, TypeError) as exc:
        raise ValueError(f"Montant invalide : {value!r}") from exc


def round_cents(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


@dataclass(frozen=True, slots=True)
class Money:
    amount: Decimal
    currency: str = DEFAULT_CURRENCY

    def __post_init__(self) -> None:
        object.__setattr__(self, "amount", to_decimal(self.amount))

    @classmethod
    def zero(cls, currency: str = DEFAULT_CURRENCY) -> Money:
        return cls(Decimal("0"), currency)

    def _check(self, other: object) -> Money:
        if not isinstance(other, Money):
            raise TypeError("Opération possible uniquement entre deux Money.")
        if other.currency != self.currency:
            raise ValueError(f"Devises différentes : {self.currency} et {other.currency}.")
        return other

    def __add__(self, other: Money) -> Money:
        return Money(self.amount + self._check(other).amount, self.currency)

    def __sub__(self, other: Money) -> Money:
        return Money(self.amount - self._check(other).amount, self.currency)

    def __mul__(self, factor: Decimal | int) -> Money:
        return Money(self.amount * to_decimal(factor), self.currency)

    __rmul__ = __mul__

    def __neg__(self) -> Money:
        return Money(-self.amount, self.currency)

    def __lt__(self, other: Money) -> bool:
        return self.amount < self._check(other).amount

    def __le__(self, other: Money) -> bool:
        return self.amount <= self._check(other).amount

    def rounded(self) -> Money:
        return Money(round_cents(self.amount), self.currency)

    def __str__(self) -> str:
        q = round_cents(self.amount)
        sign = "-" if q < 0 else ""
        units, cents = f"{abs(q):.2f}".split(".")
        groups = f"{int(units):,}".replace(",", " ")
        symbol = "€" if self.currency == "EUR" else self.currency
        return f"{sign}{groups},{cents} {symbol}"


def line_total(unit_price: Money, quantity: Decimal | int, discount: Money | None = None) -> Money:
    """Total d'une ligne, arrondi au centime (SPEC §9.1)."""
    total = unit_price * quantity
    if discount is not None:
        total = total - discount
    return total.rounded()


def sum_lines(lines: Iterable[Money], currency: str = DEFAULT_CURRENCY) -> Money:
    """Somme de lignes déjà arrondies."""
    total = Money.zero(currency)
    for line in lines:
        total = total + line.rounded()
    return total


def amount_field(**kwargs) -> models.DecimalField:
    """Montant : numeric(12,2)."""
    return models.DecimalField(max_digits=12, decimal_places=2, **kwargs)


def unit_cost_field(**kwargs) -> models.DecimalField:
    """Coût unitaire ou prix moyen pondéré : numeric(14,4)."""
    return models.DecimalField(max_digits=14, decimal_places=4, **kwargs)
