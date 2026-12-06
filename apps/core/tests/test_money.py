from decimal import Decimal

import pytest

from apps.core.money import Money, line_total, sum_lines


def test_round_half_up_per_line():
    assert line_total(Money("0.125"), 1).amount == Decimal("0.13")
    assert line_total(Money("10.005"), 3).amount == Decimal("30.02")  # 30.015 → 30.02


def test_total_is_sum_of_rounded_lines_not_rounded_sum():
    lines = [line_total(Money("0.333"), 1) for _ in range(3)]
    assert sum_lines(lines).amount == Decimal("0.99")


def test_discount_applied_before_rounding():
    assert line_total(Money("19.99"), 2, discount=Money("5.005")).amount == Decimal("34.98")


def test_float_is_refused():
    with pytest.raises(TypeError):
        Money(1.1)  # type: ignore[arg-type]


def test_currencies_cannot_be_mixed():
    with pytest.raises(ValueError, match="Devises"):
        Money("1", "EUR") + Money("1", "USD")


def test_french_format():
    assert str(Money("12345.6")) == "12 345,60 €"
    assert str(Money("-3")) == "-3,00 €"
