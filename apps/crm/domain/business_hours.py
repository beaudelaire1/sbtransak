"""Heures ouvrées (CRM-04) : échéance d'une demande en heures ouvrées, heure de Cayenne."""

from __future__ import annotations

from datetime import datetime, timedelta

from apps.core.time import BUSINESS_TZ


def add_business_hours(
    start: datetime, hours: int, *, open_hour: int, close_hour: int, days: tuple[int, ...]
) -> datetime:
    """Ajoute `hours` heures ouvrées à `start`. Les jours ouvrés sont numérotés de 0 (lundi) à 6."""
    if not days or close_hour <= open_hour:
        return start + timedelta(hours=hours)
    current = start.astimezone(BUSINESS_TZ)
    remaining = timedelta(hours=hours)
    for _ in range(366):
        day_open = current.replace(hour=open_hour, minute=0, second=0, microsecond=0)
        day_close = current.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(hours=close_hour)
        if current.weekday() in days and current < day_close:
            begin = max(current, day_open)
            available = day_close - begin
            if remaining <= available:
                return begin + remaining
            remaining -= available
        current = (current + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return start + timedelta(hours=hours)
