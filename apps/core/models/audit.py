from django.conf import settings
from django.db import models

from .base import BaseModel


class AuditEntry(BaseModel):
    """Journal d'audit (ARCHITECTURE.md §5.9). Ajout seul, garanti par trigger."""

    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    action = models.CharField(max_length=100)
    entity_type = models.CharField(max_length=100, blank=True)
    entity_id = models.CharField(max_length=64, blank=True)
    changes = models.JSONField(default=dict, blank=True)
    ip = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=300, blank=True)
    request_id = models.CharField(max_length=64, blank=True)
    at = models.DateTimeField(db_index=True)

    class Meta:
        verbose_name = "entrée d'audit"
        verbose_name_plural = "journal d'audit"
        ordering = ["-at"]
        indexes = [models.Index(fields=["entity_type", "entity_id"])]
        permissions = [("view_audit_log", "Consulter le journal d'audit")]

    def __str__(self) -> str:
        return f"{self.at:%Y-%m-%d %H:%M} {self.action}"


class AccessLogEntry(BaseModel):
    """Journal d'accès aux données sensibles (registre, justificatifs). Conservé un an."""

    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    resource_type = models.CharField(max_length=100)
    resource_id = models.CharField(max_length=64)
    purpose = models.CharField(max_length=200)
    at = models.DateTimeField(db_index=True)

    class Meta:
        verbose_name = "consultation tracée"
        verbose_name_plural = "journal d'accès"
        ordering = ["-at"]
