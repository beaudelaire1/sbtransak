"""Événements publiés par `content` (voir core.events)."""

from dataclasses import dataclass
from typing import ClassVar
from uuid import UUID

from apps.core.events import DomainEvent


@dataclass(frozen=True, slots=True)
class LegalDocumentPublished(DomainEvent):
    name: ClassVar[str] = "content.legal_document_published.v1"
    version_id: UUID
    kind: str
    version_no: int
