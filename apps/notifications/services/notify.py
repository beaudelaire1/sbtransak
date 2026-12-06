from collections.abc import Iterable
from uuid import UUID

from apps.notifications.models import Notification


def notify(
    *,
    recipients: Iterable[UUID],
    kind: str,
    title: str,
    body: str = "",
    link: str = "",
    level: str = Notification.Level.INFO,
    dedup_key: str,
) -> int:
    """Crée une notification par destinataire. Idempotent par `dedup_key` + destinataire.

    À appeler depuis un gestionnaire d'événements (transaction ouverte). Renvoie le nombre créé.
    """
    if link and not link.startswith("/"):
        raise ValueError("Lien de notification interne uniquement (chemin commençant par /).")
    created = 0
    for user_id in dict.fromkeys(recipients):
        _, was_created = Notification.objects.get_or_create(
            dedup_key=f"{dedup_key}:{user_id}",
            defaults={
                "recipient_id": user_id,
                "kind": kind,
                "title": title[:200],
                "body": body[:500],
                "link": link,
                "level": level,
            },
        )
        created += was_created
    return created
