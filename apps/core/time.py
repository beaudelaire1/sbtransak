"""Temps métier (ARCHITECTURE.md §5.16).

Stockage en UTC. Les dates métier (facture, exercice, jour d'indicateur) sont
calculées dans le fuseau de Cayenne (UTC−3, sans heure d'été).
"""

from __future__ import annotations

from datetime import date, datetime
from zoneinfo import ZoneInfo

from django.utils import timezone

BUSINESS_TZ = ZoneInfo("America/Cayenne")


def now() -> datetime:
    return timezone.now()


def business_date(at: datetime | None = None) -> date:
    """Date métier à Cayenne. Après 21 h locales, la date UTC est déjà celle du lendemain."""
    at = at or now()
    if timezone.is_naive(at):
        raise ValueError("business_date() attend une date avec fuseau.")
    return at.astimezone(BUSINESS_TZ).date()


def business_year(at: datetime | None = None) -> int:
    return business_date(at).year
