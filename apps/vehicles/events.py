"""Événements publiés par `vehicles`."""

from dataclasses import dataclass
from typing import ClassVar
from uuid import UUID

from apps.core.events import DomainEvent


@dataclass(frozen=True, slots=True)
class VehicleReady(DomainEvent):
    name: ClassVar[str] = "vehicles.vehicle_ready.v1"
    vehicle_id: UUID
    product_id: UUID
