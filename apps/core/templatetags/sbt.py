"""Filtres d'affichage communs : montants en euros et nombres à la française."""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from django import template

register = template.Library()
NBSP = " "  # espace fine insécable, séparateur de milliers


def _group(n: int) -> str:
    return f"{n:,}".replace(",", NBSP)


@register.filter
def euros(value, decimals: str = "auto") -> str:
    """15900 → « 15 900 € » ; 12.5 → « 12,50 € ». `decimals` : "auto", "0" ou "2"."""
    if value in (None, ""):
        return ""
    try:
        d = Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    except InvalidOperation, ValueError:
        return ""
    sign = "−" if d < 0 else ""
    d = abs(d)
    whole = int(d)
    cents = int((d - whole) * 100)
    if decimals == "0" or (decimals == "auto" and cents == 0):
        return f"{sign}{_group(whole)} €"
    return f"{sign}{_group(whole)},{cents:02d} €"


@register.filter
def number(value) -> str:
    if value in (None, ""):
        return ""
    try:
        return _group(int(value))
    except TypeError, ValueError:
        return str(value)


@register.filter
def amount(value, places: int = 2) -> str:
    """Montant hors euro ou coût unitaire : 1234.5 → « 1 234,50 » ; `places` décimales (4 pour un PMP)."""
    if value in (None, ""):
        return ""
    try:
        q = Decimal(1).scaleb(-int(places))
        d = Decimal(str(value)).quantize(q, rounding=ROUND_HALF_UP)
    except InvalidOperation, ValueError, TypeError:
        return ""
    sign = "−" if d < 0 else ""
    whole, _, frac = f"{abs(d):f}".partition(".")
    return f"{sign}{_group(int(whole))}" + (f",{frac}" if frac else "")


@register.filter
def get_item(mapping, key):
    """Valeur d'un dictionnaire par clé (clé UUID ou texte) ; vide si absente."""
    if not mapping:
        return None
    return mapping.get(key)


@register.simple_tag
def icon(name: str, css_class: str = "") -> str:
    """Icône du sprite `static/img/icons.svg` (Lucide, ISC), décorative : masquée aux lecteurs d'écran."""
    from django.templatetags.static import static
    from django.utils.html import format_html

    return format_html(
        '<svg class="icon{}" aria-hidden="true" focusable="false"><use href="{}#{}"></use></svg>',
        f" {css_class}" if css_class else "",
        static("img/icons.svg"),
        name,
    )
