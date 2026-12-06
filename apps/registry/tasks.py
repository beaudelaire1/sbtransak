"""Tâches du registre."""

from django.tasks import task

from apps.registry.services.register import purge_access_log


@task
def purge_register_access_log() -> int:
    """Purge quotidienne des traces de consultation de plus d'un an (REG-05)."""
    return purge_access_log()
