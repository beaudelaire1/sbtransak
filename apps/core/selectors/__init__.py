from django.db.models import Count, Q, QuerySet

from apps.core.models import AuditEntry, DecisionGate, OutboxEvent


def decision_gates() -> QuerySet[DecisionGate]:
    return DecisionGate.objects.select_related("decided_by").order_by("code")


def audit_entries(
    *,
    entity_type: str | None = None,
    entity_id: str | None = None,
    q: str = "",
    actor_email: str = "",
    since=None,
    until=None,
) -> QuerySet[AuditEntry]:
    from apps.core.time import BUSINESS_TZ

    qs = AuditEntry.objects.select_related("actor")
    if q:
        qs = qs.filter(
            Q(action__icontains=q)
            | Q(entity_type__icontains=q)
            | Q(entity_id__icontains=q)
            | Q(request_id__icontains=q)
        )
    if actor_email:
        qs = qs.filter(actor__email__icontains=actor_email)
    if since:
        from datetime import datetime, time

        qs = qs.filter(at__gte=datetime.combine(since, time.min, tzinfo=BUSINESS_TZ))
    if until:
        from datetime import datetime, time, timedelta

        qs = qs.filter(at__lt=datetime.combine(until + timedelta(days=1), time.min, tzinfo=BUSINESS_TZ))
    if entity_type:
        qs = qs.filter(entity_type=entity_type)
    if entity_id:
        qs = qs.filter(entity_id=entity_id)
    return qs.order_by("-at")


def outbox_health() -> dict[str, int]:
    return OutboxEvent.objects.aggregate(
        pending=Count("id", filter=Q(processed_at__isnull=True, quarantined_at__isnull=True)),
        quarantined=Count("id", filter=Q(quarantined_at__isnull=False)),
    )
