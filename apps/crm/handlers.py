"""Abonnements de `crm` aux événements d'autres modules (par nom, jamais par import)."""

from typing import Any
from uuid import UUID

from apps.core.events import subscribe
from apps.core.usecase import UseCaseContext


@subscribe("sales.order_confirmed.v1")
def on_order_confirmed(payload: dict[str, Any], event_id: UUID) -> None:
    """Commande confirmée issue d'un prospect : clôture « gagné » automatique (CRM-08)."""
    from apps.crm.services.leads import win_lead

    if payload.get("lead_id"):
        win_lead(
            UseCaseContext.system(),
            lead_id=UUID(payload["lead_id"]),
            order_id=str(payload.get("order_number") or payload.get("order_id", "")),
        )
