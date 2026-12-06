"""Tâches des ventes."""

from django.tasks import task

from apps.sales.services.selling import expire_quotes as _expire_quotes


@task
def expire_quotes() -> int:
    """§7.3 : un devis envoyé expire à la fin du jour de validité (heure de Cayenne)."""
    return _expire_quotes()


@task
def purge_carts() -> int:
    """Paniers inactifs depuis 30 jours (SAL-01 : le panier ne fige rien, il peut disparaître)."""
    from apps.sales.services.online import purge_expired_carts

    return purge_expired_carts()
