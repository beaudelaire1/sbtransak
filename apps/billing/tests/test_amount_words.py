"""Montant en toutes lettres (« Arrêté la présente facture à la somme de… »)."""

from decimal import Decimal

import pytest

from apps.billing.domain.amount_words import amount_in_words


@pytest.mark.parametrize(
    ("amount", "words"),
    [
        ("0", "zéro euro"),
        ("1", "un euro"),
        ("21", "vingt et un euros"),
        ("71", "soixante et onze euros"),
        ("80", "quatre-vingts euros"),
        ("81", "quatre-vingt-un euros"),
        ("200", "deux cents euros"),
        ("201", "deux cent un euros"),
        ("1000", "mille euros"),
        ("2080", "deux mille quatre-vingts euros"),
        ("24.90", "vingt-quatre euros et quatre-vingt-dix centimes"),
        ("28900", "vingt-huit mille neuf cents euros"),
        ("1000000", "un million d'euros"),
    ],
)
def test_amount_in_words(amount, words):
    assert amount_in_words(Decimal(amount)) == words
