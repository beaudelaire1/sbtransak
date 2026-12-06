"""Événements publiés par `crm` (voir core.events)."""

from dataclasses import dataclass
from typing import ClassVar
from uuid import UUID

from apps.core.events import DomainEvent


@dataclass(frozen=True, slots=True)
class InquiryReceived(DomainEvent):
    name: ClassVar[str] = "crm.inquiry_received.v1"
    inquiry_id: UUID
    party_id: UUID
    kind: str
    channel: str


@dataclass(frozen=True, slots=True)
class InquiryAssigned(DomainEvent):
    name: ClassVar[str] = "crm.inquiry_assigned.v1"
    inquiry_id: UUID
    assigned_to_id: UUID
    automatic: bool


@dataclass(frozen=True, slots=True)
class InquiryEscalated(DomainEvent):
    name: ClassVar[str] = "crm.inquiry_escalated.v1"
    inquiry_id: UUID


@dataclass(frozen=True, slots=True)
class LeadClosed(DomainEvent):
    name: ClassVar[str] = "crm.lead_closed.v1"
    lead_id: UUID
    status: str


@dataclass(frozen=True, slots=True)
class FollowUpDue(DomainEvent):
    name: ClassVar[str] = "crm.follow_up_due.v1"
    follow_up_id: UUID
    assigned_to_id: UUID
