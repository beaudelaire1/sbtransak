"""Événements publiés par `identity` (voir core.events)."""

from dataclasses import dataclass
from typing import ClassVar
from uuid import UUID

from apps.core.events import DomainEvent


@dataclass(frozen=True, slots=True)
class StaffInvited(DomainEvent):
    name: ClassVar[str] = "identity.staff_invited.v1"
    user_id: UUID
    invited_by_id: UUID | None


@dataclass(frozen=True, slots=True)
class StaffDeactivated(DomainEvent):
    name: ClassVar[str] = "identity.staff_deactivated.v1"
    user_id: UUID
