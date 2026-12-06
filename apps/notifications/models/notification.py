from django.conf import settings
from django.db import models

from apps.core.models.base import BaseModel


class Notification(BaseModel):
    """Notification interne (SPEC §6.15), affichée en gestion et dans l'espace client."""

    class Level(models.TextChoices):
        INFO = "INFO", "Information"
        ACTION = "ACTION", "Action attendue"
        ALERT = "ALERT", "Alerte"

    recipient = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    kind = models.CharField(max_length=60)
    level = models.CharField(max_length=8, choices=Level.choices, default=Level.INFO)
    title = models.CharField(max_length=200)
    body = models.CharField(max_length=500, blank=True)
    link = models.CharField(max_length=300, blank=True)
    dedup_key = models.CharField(max_length=200, unique=True)
    read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "notification"
        ordering = ["-created_at"]
        indexes = [
            models.Index(
                fields=["recipient", "created_at"],
                name="notification_unread_idx",
                condition=models.Q(read_at__isnull=True),
            )
        ]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(level__in=["INFO", "ACTION", "ALERT"]), name="notification_level"
            ),
            models.CheckConstraint(
                condition=models.Q(link="") | models.Q(link__startswith="/"),
                name="notification_link_internal",
            ),
        ]

    def __str__(self) -> str:
        return self.title
