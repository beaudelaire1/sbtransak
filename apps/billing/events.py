"""Événements publiés par `billing` (voir core.events)."""

from dataclasses import dataclass
from typing import ClassVar
from uuid import UUID

from apps.core.events import DomainEvent


@dataclass(frozen=True, slots=True)
class InvoiceIssued(DomainEvent):
    name: ClassVar[str] = "billing.invoice_issued.v1"
    invoice_id: UUID
    number: str
    kind: str
    order_id: UUID


@dataclass(frozen=True, slots=True)
class PaymentRecorded(DomainEvent):
    name: ClassVar[str] = "billing.payment_recorded.v1"
    payment_id: UUID
    order_id: UUID
    amount: str
    method: str
