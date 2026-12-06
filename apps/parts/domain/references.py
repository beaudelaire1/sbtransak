"""Références de pièces (PRT-03, ARCHITECTURE §5.11). Même fonction à l'indexation et à la requête."""

import re

_NON_ALNUM = re.compile(r"[^0-9A-Z]")


def normalize_reference(raw: str) -> str:
    """Majuscules, caractères non alphanumériques retirés : « 7701-208 265 » → « 7701208265 »."""
    import unicodedata

    value = unicodedata.normalize("NFKD", raw or "").encode("ascii", "ignore").decode().upper()
    return _NON_ALNUM.sub("", value)
