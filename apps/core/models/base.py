"""Modèles de base (ARCHITECTURE.md §7.2).

- Clé primaire UUIDv7 (`uuid.uuid7()` de Python 3.14), triable dans le temps.
- `created_at`, `updated_at` sur tout modèle ; `version` pour le verrou optimiste.
"""

from __future__ import annotations

import uuid

from django.conf import settings
from django.db import models
from django.db.models import F

from apps.core.errors import StaleObject


def uuid7() -> uuid.UUID:
    return uuid.uuid7()


class BaseModel(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid7, editable=False)
    created_at = models.DateTimeField(auto_now_add=True, editable=False)
    updated_at = models.DateTimeField(auto_now=True, editable=False)

    class Meta:
        abstract = True


class VersionedModel(BaseModel):
    """Agrégat édité en gestion : verrou optimiste par `version`."""

    version = models.PositiveIntegerField(default=1, editable=False)

    class Meta:
        abstract = True

    def save_versioned(self, *, expected_version: int, update_fields: list[str]) -> None:
        """Enregistre si personne n'a modifié la fiche depuis `expected_version`."""
        values = {f: getattr(self, f) for f in update_fields}
        updated = (
            type(self)
            ._base_manager.filter(pk=self.pk, version=expected_version)
            .update(**values, version=F("version") + 1, updated_at=models.functions.Now())
        )
        if updated != 1:
            raise StaleObject()
        self.refresh_from_db(fields=["version", "updated_at"])


class StatusChangeBase(BaseModel):
    """Historique d'un agrégat à statut (M4). Ajout seul."""

    from_status = models.CharField(max_length=40)
    to_status = models.CharField(max_length=40)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    reason = models.TextField(blank=True)

    class Meta:
        abstract = True
        ordering = ["created_at"]
