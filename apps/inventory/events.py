"""Événements publiés par `inventory`."""

from dataclasses import dataclass
from typing import ClassVar
from uuid import UUID

from apps.core.events import DomainEvent


@dataclass(frozen=True, slots=True)
class StockLow(DomainEvent):
    """Récapitulatif quotidien des articles sous le seuil (STK-07)."""

    name: ClassVar[str] = "inventory.stock_low.v1"
    day: str
    product_ids: list[str]


@dataclass(frozen=True, slots=True)
class AllocationExpired(DomainEvent):
    name: ClassVar[str] = "inventory.allocation_expired.v1"
    allocation_id: UUID
    product_id: UUID
    holder: str
