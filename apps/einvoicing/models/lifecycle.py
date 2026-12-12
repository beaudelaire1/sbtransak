"""Facture électronique et journal de cycle de vie, repris du studio.

`EInvoiceRecord` : une ligne par facture émise (identifiant de la facture, sans clé étrangère vers
`billing`, couche supérieure), le PDF Factur-X scellé et l'état de transmission à la plateforme.

`LifecycleEvent` : journal en ajout seul. Chaque événement porte l'empreinte SHA-256 de l'événement
précédent de la même facture : modifier un événement ancien casse la chaîne (`verify_chain`).
Un déclencheur PostgreSQL interdit toute modification ou suppression (migration 0001).
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from typing import Any

from django.conf import settings
from django.db import models

from apps.core.models.base import BaseModel
from apps.einvoicing.domain.codelists import LifecycleState

GENESIS_HASH = "0" * 64


def _serialize_payload(payload: Any) -> str:
    if payload is None:
        return ""
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str, ensure_ascii=False)


def compute_event_hash(
    *, invoice_id: str, state: str, occurred_at: datetime, payload: Any, previous_hash: str
) -> str:
    """Empreinte chaînée : dépend de l'événement et de l'empreinte précédente."""
    parts = [
        str(invoice_id),
        str(state),
        occurred_at.astimezone(UTC).isoformat() if occurred_at.tzinfo else occurred_at.isoformat(),
        _serialize_payload(payload),
        previous_hash or GENESIS_HASH,
    ]
    return hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()


class EInvoiceRecord(BaseModel):
    invoice_id = models.UUIDField("facture", unique=True)
    number = models.CharField("numéro", max_length=24, unique=True)
    type_code = models.CharField("type (UNTDID 1001)", max_length=3)
    profile = models.CharField("profil Factur-X", max_length=12)
    file = models.ForeignKey("core.StoredFile", on_delete=models.PROTECT, related_name="+")
    xml_sha256 = models.CharField(max_length=64)
    buyer_siret = models.CharField("SIRET de l'acheteur", max_length=14, blank=True)
    lifecycle_state = models.CharField(
        "état", max_length=20, choices=LifecycleState.choices, default=LifecycleState.ISSUED
    )
    provider = models.CharField("plateforme", max_length=20, blank=True)
    external_id = models.CharField("identifiant plateforme", max_length=100, blank=True, db_index=True)

    class Meta:
        verbose_name = "facture électronique"
        verbose_name_plural = "factures électroniques"
        ordering = ["-created_at"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(lifecycle_state__in=LifecycleState.values), name="einvoice_lifecycle_state"
            ),
            models.CheckConstraint(
                condition=models.Q(type_code__in=["380", "381", "384", "386"]), name="einvoice_type_code"
            ),
        ]

    def __str__(self) -> str:
        return self.number


class LifecycleEvent(BaseModel):
    record = models.ForeignKey("einvoicing.EInvoiceRecord", on_delete=models.PROTECT, related_name="events")
    state = models.CharField(max_length=20, choices=LifecycleState.choices)
    source = models.CharField(max_length=60, default="system")
    payload = models.JSONField(default=dict, blank=True)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    occurred_at = models.DateTimeField()
    previous_hash = models.CharField(max_length=64)
    event_hash = models.CharField(max_length=64, unique=True)

    class Meta:
        verbose_name = "événement de cycle de vie"
        ordering = ["occurred_at", "id"]
        indexes = [models.Index(fields=["record", "occurred_at"])]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(state__in=LifecycleState.values), name="einvoice_event_state"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.record_id} · {self.state}"

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self._state.adding:
            raise PermissionError("Journal de cycle de vie en ajout seul : un événement ne se modifie pas.")
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any):
        raise PermissionError("Journal de cycle de vie en ajout seul : un événement ne se supprime pas.")
