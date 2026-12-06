from django.conf import settings
from django.db import models

from apps.core.models.base import BaseModel


class Favorite(BaseModel):
    """Favori d'un client connecté (ACC-04). Les alertes exigent un consentement « Alertes »."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    product = models.ForeignKey("catalog.Product", on_delete=models.CASCADE, related_name="+")

    class Meta:
        verbose_name = "favori"
        ordering = ["-created_at"]
        constraints = [models.UniqueConstraint(fields=["user", "product"], name="favorite_unique")]
