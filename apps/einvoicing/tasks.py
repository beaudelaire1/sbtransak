"""Tâches asynchrones du module `einvoicing` (django.tasks)."""

from __future__ import annotations

from django.tasks import task


@task
def transmit_invoice(record_id: str) -> str:
    """Dépose une facture sur la plateforme agréée configurée (programmé après l'émission)."""
    from apps.einvoicing.services.transmission import submit_to_pdp

    return submit_to_pdp(record_id).external_id
