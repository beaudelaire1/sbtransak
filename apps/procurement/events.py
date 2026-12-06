"""Événements publiés par `procurement` (voir core.events)."""

from dataclasses import dataclass
from typing import ClassVar
from uuid import UUID

from apps.core.events import DomainEvent


@dataclass(frozen=True, slots=True)
class PurchaseOrderSent(DomainEvent):
    name: ClassVar[str] = "procurement.purchase_order_sent.v1"
    order_id: UUID
    number: str
    supplier_id: UUID


@dataclass(frozen=True, slots=True)
class ReceiptPosted(DomainEvent):
    name: ClassVar[str] = "procurement.receipt_posted.v1"
    receipt_id: UUID
    number: str
    purchase_order_id: UUID | None
    lines: int
