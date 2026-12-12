"""Suivi d'une commande en étapes, lisible par le client et par la gestion.

Calcul pur : aucun accès à la base. Les dates viennent de l'historique des statuts (§7.4, §7.5).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from apps.sales.domain.states import FulfillmentStatus, OrderStatus

PICKUP = "PICKUP"


@dataclass(frozen=True, slots=True)
class ProgressStep:
    key: str
    label: str
    done: bool
    current: bool
    at: datetime | None


@dataclass(frozen=True, slots=True)
class OrderProgress:
    """`headline` : statut tel que le client le lit ; `tone` : ok, gold, muted ou danger."""

    stage: str
    headline: str
    tone: str
    steps: tuple[ProgressStep, ...]


@dataclass(frozen=True, slots=True)
class FulfillmentFacts:
    status: str
    ready_at: datetime | None
    handed_over_at: datetime | None


def _labels(method: str) -> dict[str, str]:
    pickup = method == PICKUP
    return {
        "received": "Commande reçue",
        "confirmed": "Confirmée",
        "ready": "Prête à retirer" if pickup else "Prête à livrer",
        "handed_over": "Retirée" if pickup else "Livrée",
        "completed": "Terminée",
    }


def order_progress(
    *,
    status: str,
    method: str,
    fulfillment_status: str,
    received_at: datetime,
    confirmed_at: datetime | None,
    completed_at: datetime | None,
    fulfillments: list[FulfillmentFacts],
) -> OrderProgress:
    """Étapes : reçue, confirmée, prête, remise, terminée (la commande est terminée une fois remise et
    facturée en totalité, §7.4)."""
    labels = _labels(method)
    live = [f for f in fulfillments if f.status != FulfillmentStatus.CANCELLED]
    ready_dates = [f.ready_at or f.handed_over_at for f in live if f.status != FulfillmentStatus.PLANNED]
    handed = [
        f.handed_over_at for f in live if f.status == FulfillmentStatus.HANDED_OVER and f.handed_over_at
    ]
    reached = {
        "received": received_at,
        "confirmed": confirmed_at,
        "ready": min((d for d in ready_dates if d), default=None),
        "handed_over": max(handed) if fulfillment_status == "FULFILLED" and handed else None,
        "completed": completed_at,
    }
    order_keys = list(labels)
    done_keys = [k for k in order_keys if reached[k] is not None]
    if status in (OrderStatus.SUBMITTED, OrderStatus.DRAFT):
        done_keys = ["received"]
    if status == OrderStatus.COMPLETED:
        done_keys = order_keys
    last = order_keys.index(done_keys[-1]) if done_keys else -1
    terminal = status in (OrderStatus.CANCELLED, OrderStatus.REJECTED)
    current = None if terminal or status == OrderStatus.COMPLETED else order_keys[min(last + 1, 4)]
    steps = tuple(
        ProgressStep(
            key=k,
            label=labels[k],
            done=i <= last,
            current=k == current,
            at=reached[k] if i <= last else None,
        )
        for i, k in enumerate(order_keys)
    )
    headline, tone = _headline(status, method, fulfillment_status, live)
    return OrderProgress(
        stage=done_keys[-1] if done_keys else "received", headline=headline, tone=tone, steps=steps
    )


def _headline(
    status: str, method: str, fulfillment_status: str, live: list[FulfillmentFacts]
) -> tuple[str, str]:
    pickup = method == PICKUP
    if status == OrderStatus.SUBMITTED:
        return "En attente de confirmation", "gold"
    if status == OrderStatus.REJECTED:
        return "Refusée", "danger"
    if status == OrderStatus.CANCELLED:
        return "Annulée", "danger"
    if status == OrderStatus.COMPLETED:
        return "Terminée", "ok"
    if status == OrderStatus.DRAFT:
        return "En cours de saisie", "muted"
    if fulfillment_status == "FULFILLED":
        return ("Retirée" if pickup else "Livrée"), "ok"
    if any(f.status == FulfillmentStatus.READY for f in live):
        return ("Prête à retirer" if pickup else "Prête à être livrée"), "gold"
    if fulfillment_status == "PARTIAL":
        return ("Retirée en partie" if pickup else "Livrée en partie"), "gold"
    return "Confirmée, en préparation", "gold"
