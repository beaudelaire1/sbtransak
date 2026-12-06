"""Verrous de décision (ARCHITECTURE.md §5.15).

Une fonctionnalité qui dépend d'une décision non tranchée appelle
`gates.require("D-04")`. Tant que la décision n'est pas enregistrée, elle est
bloquée côté serveur et l'interface affiche « Fonction non activée ».
"""

from typing import Any

from apps.core.domain.gates import GateStatus
from apps.core.errors import GateNotDecided
from apps.core.models import DecisionGate


def is_decided(code: str) -> bool:
    return DecisionGate.objects.filter(code=code, status=GateStatus.DECIDED).exists()


def require(code: str) -> dict[str, Any]:
    """Lève `GateNotDecided` si la décision est en attente. Renvoie ses paramètres."""
    gate = DecisionGate.objects.filter(code=code).only("status", "parameters").first()
    if gate is None or gate.status != GateStatus.DECIDED:
        raise GateNotDecided(code)
    return gate.parameters
