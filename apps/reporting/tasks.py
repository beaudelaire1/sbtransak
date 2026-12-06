"""Tâches du module `reporting` (django.tasks)."""

from datetime import timedelta

from django.tasks import task

from apps.core import time


@task
def daily_snapshot() -> int:
    """RPT-04 : à 00:20 (Cayenne), fige les indicateurs de la veille."""
    from apps.reporting.services.metrics import take_snapshot

    return take_snapshot(time.business_date() - timedelta(days=1))
