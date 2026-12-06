from django.db import transaction

from apps.core.errors import BusinessRuleViolation
from apps.core.usecase import UseCaseContext, use_case
from apps.notifications.models import EmailMessage


@use_case(permission="notifications.resend_email", audit="email.resend")
def resend_email(ctx: UseCaseContext, *, message_id) -> EmailMessage:
    message = EmailMessage.objects.select_for_update().get(pk=message_id)
    if message.status != EmailMessage.Status.FAILED:
        raise BusinessRuleViolation("email_not_failed", "Seul un e-mail en échec peut être renvoyé.")
    message.status = EmailMessage.Status.QUEUED
    message.error = ""
    message.save(update_fields=["status", "error", "updated_at"])
    ctx.audit(message, to=message.to, template=message.template)
    from apps.notifications.tasks import send_email_message

    transaction.on_commit(lambda: send_email_message.enqueue(str(message.pk)))
    return message
