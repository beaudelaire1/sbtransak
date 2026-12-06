from typing import Any

from django.db import transaction

from apps.notifications.domain.templates import EMAILS
from apps.notifications.models import EmailMessage


def queue_email(*, to: str, template: str, context: dict[str, Any], dedup_key: str) -> EmailMessage:
    """Met un e-mail en file. Idempotent par `dedup_key`. L'envoi se fait après validation."""
    if template not in EMAILS:
        raise ValueError(f"Gabarit d'e-mail inconnu : {template}")
    message, created = EmailMessage.objects.get_or_create(
        dedup_key=dedup_key, defaults={"to": to, "template": template, "context": context}
    )
    if created:
        from apps.notifications.tasks import send_email_message

        transaction.on_commit(lambda: send_email_message.enqueue(str(message.pk)))
    return message
