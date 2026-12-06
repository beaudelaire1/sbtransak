"""VIN et immatriculation (VEH-02, VEH-06)."""

import re

_VIN = re.compile(r"^[A-HJ-NPR-Z0-9]{17}$")


def normalize_vin(raw: str) -> str:
    """Majuscules, sans espace ni tiret. Lève ValueError si le VIN n'a pas 17 caractères valides."""
    value = re.sub(r"[\s-]", "", raw or "").upper()
    if not value:
        return ""
    if not _VIN.fullmatch(value):
        raise ValueError("Le VIN compte 17 caractères (lettres I, O et Q exclues).")
    return value


def normalize_plate(raw: str) -> str:
    value = re.sub(r"[\s-]", "", raw or "").upper()
    if len(value) == 7 and value[:2].isalpha() and value[2:5].isdigit() and value[5:].isalpha():
        return f"{value[:2]}-{value[2:5]}-{value[5:]}"
    return value


def mask_plate(plate: str) -> str:
    """« AB-123-CD » → « AB-•••-CD » : affichage public partiel autorisé (VEH-06)."""
    if not plate:
        return ""
    if len(plate) == 9 and plate[2] == "-" and plate[6] == "-":
        return f"{plate[:2]}-•••-{plate[7:]}"
    return plate[:2] + "•" * max(0, len(plate) - 4) + plate[-2:]
