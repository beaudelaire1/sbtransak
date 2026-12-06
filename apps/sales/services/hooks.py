"""Point d'extension : informations financières d'une commande, fournies par `billing` (couche supérieure).

`billing` s'enregistre au démarrage (`BillingConfig.ready`). `sales` en a besoin pour la remise d'un
véhicule (commande soldée, SAL-14), l'annulation (remboursement et avoirs préalables, SAL-12) et la clôture
(toutes les lignes facturées, §7.4).
"""

from __future__ import annotations

from decimal import Decimal
from typing import Protocol
from uuid import UUID


class BillingProvider(Protocol):
    def net_paid(self, order_id: UUID) -> Decimal: ...

    def invoiced_quantities(self, order_id: UUID) -> dict[UUID, int]: ...

    def cancellation_problems(self, order_id: UUID) -> list[str]: ...


_provider: BillingProvider | None = None


def register_billing_provider(provider: BillingProvider) -> None:
    global _provider
    _provider = provider


def billing() -> BillingProvider:
    if _provider is None:
        raise RuntimeError("Facturation non branchée : register_billing_provider() n'a pas été appelé.")
    return _provider
