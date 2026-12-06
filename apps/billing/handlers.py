"""Abonnements de `billing` aux événements d'autres modules (par nom, jamais par import)."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from apps.core.events import subscribe
from apps.core.usecase import UseCaseContext


@subscribe("sales.return_received.v1")
def on_return_received(payload: dict[str, Any], event_id: UUID) -> None:
    """Retour reçu : avoir préparé en brouillon pour les quantités facturées (SAL-15)."""
    from apps.billing.services.invoicing import draft_credit_notes_for_return

    draft_credit_notes_for_return(
        UseCaseContext.system(),
        return_id=UUID(str(payload["return_id"])),
        return_number=payload.get("number", ""),
    )
