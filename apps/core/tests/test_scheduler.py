"""Planificateur : chargement de la configuration et tâches quotidiennes (ARCHITECTURE.md §5.13)."""

from datetime import UTC, datetime

import pytest
from django.core.cache import cache

from apps.core.management.commands.run_scheduler import daily_due, load_schedule


def test_every_periodic_task_is_importable():
    names = {task.name for task, _ in load_schedule()}
    assert {
        "dispatch_outbox",
        "expire_allocations",
        "escalate_inquiries",
        "remind_follow_ups",
        "stock_low_digest",
        "reconcile_ledger",
    } <= names


@pytest.mark.django_db
def test_daily_task_runs_once_after_its_local_hour():
    cache.clear()
    before = datetime(2026, 12, 5, 9, 59, tzinfo=UTC)  # 06:59 à Cayenne
    after = datetime(2026, 12, 5, 10, 1, tzinfo=UTC)  # 07:01 à Cayenne
    assert not daily_due("digest", "07:00", before)
    assert daily_due("digest", "07:00", after)
    assert not daily_due("digest", "07:00", after)  # déjà fait aujourd'hui
    assert daily_due("digest", "07:00", datetime(2026, 12, 6, 10, 1, tzinfo=UTC))
