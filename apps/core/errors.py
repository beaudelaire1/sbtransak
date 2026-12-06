"""Erreurs métier et techniques (ARCHITECTURE.md §5.17)."""

from __future__ import annotations


class BusinessRuleViolation(Exception):
    """Règle métier violée. Rendue en 422 avec un message en français."""

    status_code = 422

    def __init__(self, code: str, message: str, *, field: str | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field


class InvalidTransition(BusinessRuleViolation):
    def __init__(self, source: str, target: str) -> None:
        super().__init__(
            "invalid_transition",
            f"Passage de « {source} » à « {target} » non autorisé.",
        )


class StaleObject(BusinessRuleViolation):
    """Conflit de verrou optimiste : l'enregistrement a été modifié entre-temps."""

    def __init__(self) -> None:
        super().__init__(
            "stale_object",
            "Cette fiche a été modifiée par quelqu'un d'autre. Rechargez-la avant d'enregistrer.",
        )


class GateNotDecided(BusinessRuleViolation):
    def __init__(self, code: str) -> None:
        super().__init__("gate_pending", f"Fonction non activée : décision {code} en attente.")
        self.gate_code = code


class IntegrationNotConfigured(RuntimeError):
    """Port d'intégration sans adaptateur configuré. Aucune intégration n'est simulée."""
