"""Interface `PDPClient` et objets d'échange, repris du studio.

Chaque plateforme agréée (B2Brouter, IOPOLE) implémente cette interface ; le reste du module ne
travaille qu'avec elle. Les objets échangés sont immuables et ne dépendent d'aucun modèle.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any


@dataclass(frozen=True)
class PDPSubmission:
    """Réponse de la plateforme au dépôt d'une facture."""

    external_id: str
    state: str
    accepted_at: datetime
    raw: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class PDPLifecycleEvent:
    """Événement de cycle de vie reçu de la plateforme (flux 6 DGFiP)."""

    external_id: str
    state: str
    occurred_at: datetime
    reason: str = ""
    raw: dict[str, Any] = field(default_factory=dict)


class PDPClient(ABC):
    provider: str = ""
    signature_header: str = ""

    @abstractmethod
    def submit_invoice(self, *, number: str, facturx_pdf: bytes) -> PDPSubmission:
        """Dépose un Factur-X. Lève PDPAuthError, PDPValidationError, PDPRateLimitError, PDPTransportError."""

    @abstractmethod
    def get_lifecycle(self, external_id: str) -> list[PDPLifecycleEvent]:
        """Journal des événements d'une facture déjà déposée."""

    @abstractmethod
    def lookup_directory(self, siren_or_siret: str) -> dict[str, Any] | None:
        """Recherche d'un destinataire dans l'annuaire."""

    def verify_webhook_signature(self, *, body: bytes, signature_header: str) -> bool:
        from apps.einvoicing.webhooks import verify_b2brouter_signature

        return verify_b2brouter_signature(body=body, header=signature_header)
