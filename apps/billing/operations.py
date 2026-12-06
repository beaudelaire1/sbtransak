"""Contrôles d'exploitation du paiement en ligne, appelés par `core.operations` (réglage OPS_PROBES).

Chaque sonde renvoie une liste de (code, libellé, nombre). L'alerte aux super administrateurs suit le
circuit commun : journal ERROR, puis e-mail et notification au plus une fois par heure.
"""

from __future__ import annotations

from datetime import timedelta

from apps.billing.models import OnlinePayment, ProviderEvent
from apps.billing.services.payments import net_paid
from apps.core import time
from apps.sales import api as sales

UNPROCESSED_AFTER = timedelta(minutes=15)
OVERPAYMENT_LOOKBACK = timedelta(days=90)


def payment_issues() -> list[tuple[str, str, int]]:
    now = time.now()
    issues = []
    stale = ProviderEvent.objects.filter(
        processed_at__isnull=True, created_at__lt=now - UNPROCESSED_AFTER
    ).count()
    if stale:
        issues.append(
            (
                "payment_events_unprocessed",
                "Événements de paiement en ligne non traités depuis plus de 15 minutes",
                stale,
            )
        )
    paid_orders = (
        OnlinePayment.objects.filter(
            status=OnlinePayment.Status.PAID, updated_at__gte=now - OVERPAYMENT_LOOKBACK
        )
        .order_by()
        .values_list("order_id", flat=True)
        .distinct()
    )
    over = sum(1 for order_id in paid_orders if net_paid(order_id) > sales.order(order_id).total)
    if over:
        issues.append(
            (
                "online_overpayment",
                "Commandes payées en ligne au-delà de leur total : trop-perçu à rembourser",
                over,
            )
        )
    return issues
