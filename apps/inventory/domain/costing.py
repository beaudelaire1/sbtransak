"""Prix moyen pondéré (STK-08)."""

from decimal import ROUND_HALF_UP, Decimal

FOUR = Decimal("0.0001")


def weighted_average(on_hand: int, average_cost: Decimal, quantity_in: int, unit_cost: Decimal) -> Decimal:
    """PMP après une entrée. Stock nul ou négatif avant l'entrée : le coût d'entrée devient le PMP."""
    if quantity_in <= 0:
        return average_cost
    if on_hand <= 0:
        return unit_cost.quantize(FOUR, rounding=ROUND_HALF_UP)
    total = average_cost * on_hand + unit_cost * quantity_in
    return (total / (on_hand + quantity_in)).quantize(FOUR, rounding=ROUND_HALF_UP)
