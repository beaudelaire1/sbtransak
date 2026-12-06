from django.db import transaction

from apps.core import time
from apps.core.errors import BusinessRuleViolation
from apps.core.models import OutboxEvent
from apps.core.usecase import UseCaseContext, _schedule_dispatch, use_case


@use_case(permission="core.requeue_event", audit="outbox.requeue")
def requeue_event(ctx: UseCaseContext, *, event_id) -> OutboxEvent:
    """Relance un événement en quarantaine après correction de la cause (supervision)."""
    event = OutboxEvent.objects.select_for_update().get(pk=event_id)
    if event.quarantined_at is None:
        raise BusinessRuleViolation("event_not_quarantined", "Cet événement n'est pas en quarantaine.")
    event.quarantined_at = None
    event.attempts = 0
    event.available_at = time.now()
    event.save(update_fields=["quarantined_at", "attempts", "available_at", "updated_at"])
    ctx.audit(event, name=event.name, last_error=event.last_error[:300])
    transaction.on_commit(_schedule_dispatch)
    return event
