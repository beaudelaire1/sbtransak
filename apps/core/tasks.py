"""Tâches du module core (django.tasks, backend PostgreSQL — ADR-004)."""

from django.tasks import task

from apps.core.events import dispatch_pending


@task
def dispatch_outbox() -> int:
    """Distribue les événements dus de l'outbox. Idempotent."""
    total = 0
    while (count := dispatch_pending()) > 0:
        total += count
        if count < 50:
            break
    return total
