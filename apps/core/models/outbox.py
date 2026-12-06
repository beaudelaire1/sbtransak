from django.core.serializers.json import DjangoJSONEncoder
from django.db import models

from .base import BaseModel


class OutboxEvent(BaseModel):
    """Événement de domaine écrit dans la transaction métier (ADR-005)."""

    name = models.CharField(max_length=120, db_index=True)
    payload = models.JSONField(encoder=DjangoJSONEncoder)
    occurred_at = models.DateTimeField()
    available_at = models.DateTimeField()
    attempts = models.PositiveSmallIntegerField(default=0)
    processed_at = models.DateTimeField(null=True, blank=True)
    quarantined_at = models.DateTimeField(null=True, blank=True)
    last_error = models.TextField(blank=True)
    request_id = models.CharField(max_length=64, blank=True)

    class Meta:
        verbose_name = "événement (outbox)"
        verbose_name_plural = "événements (outbox)"
        ordering = ["occurred_at"]
        permissions = [
            ("view_operations", "Superviser l'exploitation (outbox, tâches, e-mails)"),
            ("requeue_event", "Relancer un événement en quarantaine"),
        ]
        indexes = [
            models.Index(
                fields=["available_at"],
                name="outbox_pending_idx",
                condition=models.Q(processed_at__isnull=True, quarantined_at__isnull=True),
            )
        ]

    def __str__(self) -> str:
        return f"{self.name} ({self.pk})"


class ProcessedEvent(BaseModel):
    """Idempotence des gestionnaires : (événement, gestionnaire) unique."""

    event = models.ForeignKey(OutboxEvent, on_delete=models.PROTECT, related_name="processed")
    handler = models.CharField(max_length=200)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["event", "handler"], name="processed_event_unique")]
