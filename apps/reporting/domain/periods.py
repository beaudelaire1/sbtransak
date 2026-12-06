"""Périodes d'indicateurs (RPT-02) : jour, semaine, mois, année, personnalisée, et période de comparaison.

Les bornes sont des jours de Cayenne ; `bounds()` les convertit en instants UTC [début, fin[.
"""

from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from apps.core.time import BUSINESS_TZ

PRESETS = {
    "jour": "Aujourd'hui",
    "semaine": "Cette semaine",
    "mois": "Ce mois-ci",
    "annee": "Cette année",
    "perso": "Personnalisée",
}
MAX_DAYS = 3 * 366


@dataclass(frozen=True, slots=True)
class Period:
    start: date
    end: date  # inclus

    @property
    def days(self) -> int:
        return (self.end - self.start).days + 1

    def bounds(self) -> tuple[datetime, datetime]:
        since = datetime.combine(self.start, time.min, tzinfo=BUSINESS_TZ)
        until = datetime.combine(self.end + timedelta(days=1), time.min, tzinfo=BUSINESS_TZ)
        return since, until

    def label(self) -> str:
        if self.start == self.end:
            return self.start.strftime("%d/%m/%Y")
        return f"du {self.start:%d/%m/%Y} au {self.end:%d/%m/%Y}"


def _same_day(year: int, month: int, day: int) -> date:
    return date(year, month, min(day, calendar.monthrange(year, month)[1]))


def preset(name: str, today: date) -> tuple[Period, Period]:
    """Période en cours à date et période précédente comparable (même nombre de jours écoulés)."""
    if name == "jour":
        return Period(today, today), Period(today - timedelta(days=1), today - timedelta(days=1))
    if name == "semaine":
        start = today - timedelta(days=today.weekday())
        return Period(start, today), Period(start - timedelta(days=7), today - timedelta(days=7))
    if name == "mois":
        prev_month_end = today.replace(day=1) - timedelta(days=1)
        prev = Period(
            prev_month_end.replace(day=1), _same_day(prev_month_end.year, prev_month_end.month, today.day)
        )
        return Period(today.replace(day=1), today), prev
    if name == "annee":
        prev = Period(date(today.year - 1, 1, 1), _same_day(today.year - 1, today.month, today.day))
        return Period(date(today.year, 1, 1), today), prev
    raise ValueError(name)


def custom(start: date, end: date) -> tuple[Period, Period]:
    """Période libre ; la comparaison est la période de même durée qui la précède immédiatement."""
    if end < start:
        start, end = end, start
    if (end - start).days + 1 > MAX_DAYS:
        start = end - timedelta(days=MAX_DAYS - 1)
    length = timedelta(days=(end - start).days + 1)
    return Period(start, end), Period(start - length, end - length)
