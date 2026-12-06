from django.core.serializers.json import DjangoJSONEncoder
from django.db import models

from apps.core.models.base import BaseModel


class EmailMessage(BaseModel):
    """Journal d'envoi des e-mails (SPEC §6.15). Un message par destinataire."""

    class Status(models.TextChoices):
        QUEUED = "QUEUED", "En file"
        SENT = "SENT", "Envoyé"
        FAILED = "FAILED", "Échec"

    to = models.EmailField()
    template = models.CharField(max_length=80)
    context = models.JSONField(default=dict, encoder=DjangoJSONEncoder)
    status = models.CharField(max_length=8, choices=Status.choices, default=Status.QUEUED)
    dedup_key = models.CharField(max_length=200, unique=True)
    attempts = models.PositiveSmallIntegerField(default=0)
    provider_id = models.CharField(max_length=200, blank=True)
    sent_at = models.DateTimeField(null=True, blank=True)
    error = models.TextField(blank=True)

    class Meta:
        verbose_name = "e-mail"
        ordering = ["-created_at"]
        permissions = [("resend_email", "Renvoyer un e-mail en échec")]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(status__in=["QUEUED", "SENT", "FAILED"]), name="email_message_status"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.template} → {self.to}"
