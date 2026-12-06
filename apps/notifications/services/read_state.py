from uuid import UUID

from apps.core import time
from apps.notifications.models import Notification


def mark_read(*, user_id: UUID, notification_id: UUID) -> bool:
    """Marque comme lue une notification du destinataire. Hors périmètre : sans effet (404 côté vue)."""
    return bool(
        Notification.objects.filter(pk=notification_id, recipient_id=user_id, read_at__isnull=True).update(
            read_at=time.now()
        )
    )


def mark_all_read(*, user_id: UUID) -> int:
    return Notification.objects.filter(recipient_id=user_id, read_at__isnull=True).update(read_at=time.now())
