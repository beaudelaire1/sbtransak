"""Normalisation des numéros de téléphone au format E.164 (Guyane par défaut)."""

import re

_DIGITS = re.compile(r"[^\d+]")


def normalize_phone(raw: str, default_country_code: str = "594") -> str:
    """'0694 12 34 56' → '+594694123456'. Renvoie '' si vide, lève ValueError si invalide."""
    value = _DIGITS.sub("", raw or "")
    if not value:
        return ""
    if value.startswith("00"):
        value = "+" + value[2:]
    elif value.startswith("0"):
        value = f"+{default_country_code}{value[1:]}"
    elif not value.startswith("+"):
        value = f"+{default_country_code}{value}"
    if not re.fullmatch(r"\+[1-9]\d{7,14}", value):
        raise ValueError("Numéro de téléphone invalide.")
    return value
