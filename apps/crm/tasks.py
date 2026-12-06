"""Tâches du module `crm` (ARCHITECTURE §5.13). Enfilées par le planificateur."""

from __future__ import annotations

from django.tasks import task


@task
def escalate_inquiries() -> int:
    """Remonte au responsable les demandes sans réponse dans le délai ouvré (CRM-04). Toutes les 15 min."""
    from apps.core.usecase import UseCaseContext
    from apps.crm.models import Inquiry
    from apps.crm.services.inquiries import escalate_inquiry

    pending = Inquiry.objects.filter(
        status__in=("NEW", "ASSIGNED"), first_response_at__isnull=True, escalated_at__isnull=True
    ).values_list("pk", flat=True)
    return sum(1 for pk in list(pending) if escalate_inquiry(UseCaseContext.system(), inquiry_id=pk))


@task
def remind_follow_ups() -> int:
    """Notifie les relances échues (CRM-07, SPEC §12). Toutes les 15 min."""
    from apps.core import time
    from apps.core.usecase import UseCaseContext
    from apps.crm.models import FollowUp
    from apps.crm.services.leads import remind_follow_up

    due = FollowUp.objects.filter(
        status="TODO", reminded_at__isnull=True, due_at__lte=time.now()
    ).values_list("pk", flat=True)
    return sum(1 for pk in list(due) if remind_follow_up(UseCaseContext.system(), follow_up_id=pk))
