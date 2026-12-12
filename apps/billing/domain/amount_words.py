"""Montant en toutes lettres, en français, pour la mention « Arrêté à la somme de » des factures."""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

_UNITS = (
    "zéro", "un", "deux", "trois", "quatre", "cinq", "six", "sept", "huit", "neuf", "dix",
    "onze", "douze", "treize", "quatorze", "quinze", "seize", "dix-sept", "dix-huit", "dix-neuf",
)  # fmt: skip
_TENS = {2: "vingt", 3: "trente", 4: "quarante", 5: "cinquante", 6: "soixante"}


def _below_100(n: int) -> str:
    if n < 20:
        return _UNITS[n]
    tens, unit = divmod(n, 10)
    if tens in _TENS:
        if unit == 0:
            return _TENS[tens]
        return f"{_TENS[tens]}{' et ' if unit == 1 else '-'}{_UNITS[unit]}"
    if tens == 7:  # soixante-dix à soixante-dix-neuf
        return f"soixante{' et ' if unit == 1 else '-'}{_UNITS[10 + unit]}"
    # 80 à 99
    rest = n - 80
    if rest == 0:
        return "quatre-vingts"
    return f"quatre-vingt-{_UNITS[rest]}"


def _below_1000(n: int, *, final: bool = True) -> str:
    """`final` : « cents » et « quatre-vingts » ne prennent le pluriel qu'en fin de nombre."""
    hundreds, rest = divmod(n, 100)
    parts = []
    if hundreds:
        head = "cent" if hundreds == 1 else f"{_UNITS[hundreds]} cent"
        if hundreds > 1 and rest == 0 and final:
            head += "s"
        parts.append(head)
    if rest:
        words = _below_100(rest)
        if not final and words.endswith("quatre-vingts"):
            words = words[:-1]
        parts.append(words)
    return " ".join(parts)


def integer_words(n: int) -> str:
    if n < 0:
        raise ValueError("Montant négatif.")
    if n == 0:
        return "zéro"
    parts = []
    for value, singular, plural in ((10**9, "milliard", "milliards"), (10**6, "million", "millions")):
        count, n = divmod(n, value)
        if count:
            parts.append(f"{_below_1000(count)} {singular if count == 1 else plural}")
    thousands, n = divmod(n, 1000)
    if thousands:
        parts.append("mille" if thousands == 1 else f"{_below_1000(thousands, final=False)} mille")
    if n:
        parts.append(_below_1000(n))
    return " ".join(parts)


def amount_in_words(amount: Decimal) -> str:
    """Ex. 1 234,50 → « mille deux cent trente-quatre euros et cinquante centimes »."""
    cents_total = int((abs(Decimal(amount)) * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    euros, cents = divmod(cents_total, 100)
    text = f"{integer_words(euros)} euro{'s' if euros > 1 else ''}"
    if euros and euros % 1_000_000 == 0:
        text = text.replace(" euros", " d'euros")
    if cents:
        text += f" et {integer_words(cents)} centime{'s' if cents > 1 else ''}"
    return text
