"""Événements publiés par `sales` (voir core.events)."""

from dataclasses import dataclass
from typing import ClassVar
from uuid import UUID

from apps.core.events import DomainEvent


@dataclass(frozen=True, slots=True)
class QuoteSent(DomainEvent):
    name: ClassVar[str] = "sales.quote_sent.v1"
    quote_id: UUID
    number: str
    version_no: int


@dataclass(frozen=True, slots=True)
class QuoteAccepted(DomainEvent):
    name: ClassVar[str] = "sales.quote_accepted.v1"
    quote_id: UUID
    number: str
    by_customer: bool


@dataclass(frozen=True, slots=True)
class OrderSubmitted(DomainEvent):
    name: ClassVar[str] = "sales.order_submitted.v1"
    order_id: UUID
    number: str


@dataclass(frozen=True, slots=True)
class OrderConfirmed(DomainEvent):
    name: ClassVar[str] = "sales.order_confirmed.v1"
    order_id: UUID
    number: str


@dataclass(frozen=True, slots=True)
class OrderClosed(DomainEvent):
    """Commande rejetée ou annulée (SPEC §12)."""

    name: ClassVar[str] = "sales.order_closed.v1"
    order_id: UUID
    number: str
    status: str
    reason: str


@dataclass(frozen=True, slots=True)
class FulfillmentReady(DomainEvent):
    name: ClassVar[str] = "sales.fulfillment_ready.v1"
    fulfillment_id: UUID
    order_id: UUID


@dataclass(frozen=True, slots=True)
class FulfillmentHandedOver(DomainEvent):
    name: ClassVar[str] = "sales.fulfillment_handed_over.v1"
    fulfillment_id: UUID
    order_id: UUID


@dataclass(frozen=True, slots=True)
class ReturnReceived(DomainEvent):
    name: ClassVar[str] = "sales.return_received.v1"
    return_id: UUID
    order_id: UUID
    number: str = ""


@dataclass(frozen=True, slots=True)
class WithdrawalRequested(DomainEvent):
    """Rétractation demandée depuis l'espace client (SAL-16)."""

    name: ClassVar[str] = "sales.withdrawal_requested.v1"
    return_id: UUID
    order_id: UUID
    number: str
    deadline: str
