from django.db.models import Count, Q, QuerySet

from apps.notifications.models import EmailMessage, Notification


def notifications_for(user_id) -> QuerySet[Notification]:
    """Seul accès en lecture : toujours filtré sur le destinataire (isolation, ARCHITECTURE §5.10)."""
    return Notification.objects.filter(recipient_id=user_id).order_by("-created_at")


def unread_count(user_id) -> int:
    return Notification.objects.filter(recipient_id=user_id, read_at__isnull=True).count()


def email_stats() -> dict[str, int]:
    return EmailMessage.objects.aggregate(
        queued=Count("id", filter=Q(status="QUEUED")),
        sent=Count("id", filter=Q(status="SENT")),
        failed=Count("id", filter=Q(status="FAILED")),
    )


def recent_emails(*, status: str | None = None) -> QuerySet[EmailMessage]:
    qs = EmailMessage.objects.order_by("-created_at")
    return qs.filter(status=status) if status else qs
