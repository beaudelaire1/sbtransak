"""Façade publique du module `reporting`.

Seul point d'entrée autorisé pour les autres modules (règle R2).
Fonctions et DTO immuables uniquement.
"""

from __future__ import annotations

from apps.reporting.domain.periods import PRESETS, Period, custom, preset
from apps.reporting.services.metrics import (
    BY_KEY,
    INSTANT,
    METRICS,
    PERIOD,
    MetricDef,
    MetricValue,
    PopularPart,
    dashboard,
    format_value,
    history,
    popular_parts,
    take_snapshot,
)

VIEW_REPORTS = "reporting.view_reports"
VIEW_FINANCIALS = "reporting.view_financials"


def can_view(user) -> bool:
    return user.has_perm(VIEW_REPORTS) or user.has_perm(VIEW_FINANCIALS)


def can_view_financials(user) -> bool:
    """RPT-06 : CA, marge, encaissements, valeur du stock, paiements en attente."""
    return user.has_perm(VIEW_FINANCIALS)


__all__ = [
    "BY_KEY",
    "INSTANT",
    "METRICS",
    "PERIOD",
    "PRESETS",
    "VIEW_FINANCIALS",
    "VIEW_REPORTS",
    "MetricDef",
    "MetricValue",
    "Period",
    "PopularPart",
    "can_view",
    "can_view_financials",
    "custom",
    "dashboard",
    "format_value",
    "history",
    "popular_parts",
    "preset",
    "take_snapshot",
]
