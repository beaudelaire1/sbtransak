"""Tâches du module `notifications`."""

from django.tasks import task

from apps.notifications.services.send_email import send_email


@task
def send_email_message(message_id: str) -> str:
    return send_email(message_id)
