from uuid import UUID

from django.conf import settings
from django.template.loader import render_to_string

from apps.core import api as core
from apps.core import time
from apps.core.integrations import OutgoingEmail, email_sender
from apps.identity import api as identity
from apps.notifications.domain.templates import EMAILS
from apps.notifications.models import EmailMessage


def _attachments(items: list[dict]) -> list[tuple[str, bytes, str]]:
    """Pièces jointes lues au moment de l'envoi (le contenu n'est jamais copié dans la file)."""
    out = []
    for item in items:
        content, mime_type, original = core.stored_file_content(item["file_id"])
        out.append((item.get("name") or original, content, mime_type))
    return out


def send_email(message_id: str) -> str:
    """Envoie un e-mail en file. Hors de toute transaction métier. Idempotent."""
    message = EmailMessage.objects.get(pk=message_id)
    if message.status == EmailMessage.Status.SENT:
        return message.status
    spec = EMAILS[message.template]
    business = core.business_info()
    ctx = dict(message.context) | {
        "business": business,
        "business_name": business.trade_name,
        "site_url": settings.SITE_URL,
    }
    if ctx.get("password_setup_for"):  # lien à usage unique, généré à l'envoi et jamais stocké
        ctx["setup_url"] = identity.password_setup_url(UUID(ctx["password_setup_for"]))
    message.attempts += 1
    try:
        provider_id = email_sender().send(
            OutgoingEmail(
                to=[message.to],
                subject=spec.subject.format(**ctx),
                text=render_to_string(spec.text, ctx),
                html=render_to_string(spec.html, ctx),
                reply_to=ctx.get("reply_to") or None,
                attachments=_attachments(ctx.get("attachments") or []),
            )
        )
    except Exception as exc:  # noqa: BLE001 — l'échec est journalisé sur le message
        message.status = EmailMessage.Status.FAILED
        message.error = f"{type(exc).__name__}: {exc}"[:2000]
        message.save(update_fields=["status", "error", "attempts", "updated_at"])
        return message.status
    message.status = EmailMessage.Status.SENT
    message.provider_id = provider_id or ""
    message.sent_at = time.now()
    message.error = ""
    message.save(update_fields=["status", "provider_id", "sent_at", "error", "attempts", "updated_at"])
    return message.status
