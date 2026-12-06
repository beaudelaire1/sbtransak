"""Événements publiés par `catalog`."""

from dataclasses import dataclass
from typing import ClassVar
from uuid import UUID

from apps.core.events import DomainEvent


@dataclass(frozen=True, slots=True)
class ProductPublished(DomainEvent):
    name: ClassVar[str] = "catalog.product_published.v1"
    product_id: UUID
    kind: str


@dataclass(frozen=True, slots=True)
class ProductUnpublished(DomainEvent):
    name: ClassVar[str] = "catalog.product_unpublished.v1"
    product_id: UUID
    kind: str
    reason: str


@dataclass(frozen=True, slots=True)
class PriceChanged(DomainEvent):
    name: ClassVar[str] = "catalog.price_changed.v1"
    product_id: UUID
    old_price: str
    new_price: str
