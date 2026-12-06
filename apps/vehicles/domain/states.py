"""Cycle de préparation d'un véhicule (SPEC §7.2) et statut affiché calculé (VEH-04)."""

from __future__ import annotations

from collections.abc import Callable

from django.db import models

from apps.core.errors import BusinessRuleViolation
from apps.core.fsm import StateMachine, transition


class Lifecycle(models.TextChoices):
    PREPARATION = "PREPARATION", "En préparation"
    READY = "READY", "Prêt à la vente"
    WITHDRAWN = "WITHDRAWN", "Retiré de la vente"


# `inventory` (couche supérieure) enregistre ici sa vérification d'allocation active.
_allocation_checks: list[Callable[[object], bool]] = []


def register_allocation_check(check: Callable[[object], bool]) -> None:
    if check not in _allocation_checks:
        _allocation_checks.append(check)


def has_active_allocation(product_id) -> bool:
    return any(check(product_id) for check in _allocation_checks)


REQUIRED_FIELDS = {
    "year": "l'année",
    "mileage_km": "le kilométrage",
    "fuel_type": "le carburant",
    "gearbox": "la boîte de vitesses",
    "body_type": "la carrosserie",
}


def readiness_problems(vehicle) -> list[str]:
    missing = [label for f, label in REQUIRED_FIELDS.items() if getattr(vehicle, f) in (None, "")]
    problems = [f"Renseignez {', '.join(missing)}."] if missing else []
    if vehicle.condition == "USED" and not vehicle.vin:
        problems.append("Le VIN est obligatoire pour un véhicule d'occasion.")
    if not vehicle.cost_lines.filter(kind="PURCHASE").exists():
        problems.append("Saisissez le prix d'achat (ligne de coût « Achat »).")
    return problems


def _ready_guard(vehicle, ctx) -> None:
    problems = readiness_problems(vehicle)
    if problems:
        raise BusinessRuleViolation("not_ready", " ".join(problems))


def _no_allocation(vehicle, ctx) -> None:
    if has_active_allocation(vehicle.product_id):
        raise BusinessRuleViolation("allocated", "Ce véhicule est réservé : libérez d'abord la réservation.")


L = Lifecycle
LIFECYCLE_MACHINE = StateMachine(
    states=tuple(L.values),
    transitions=(
        transition(
            L.PREPARATION, L.READY, permission="vehicles.mark_ready", guard=_ready_guard, name="ready"
        ),
        transition(
            L.READY, L.PREPARATION, permission="vehicles.mark_ready", guard=_no_allocation, name="back"
        ),
        transition(
            [L.READY, L.PREPARATION],
            L.WITHDRAWN,
            permission="vehicles.withdraw",
            guard=_no_allocation,
            name="withdraw",
        ),
        transition(L.WITHDRAWN, L.PREPARATION, permission="vehicles.withdraw", name="restore"),
    ),
)


class DisplayStatus(models.TextChoices):
    PREPARATION = "PREPARATION", "En préparation"
    AVAILABLE = "AVAILABLE", "Disponible"
    RESERVED = "RESERVED", "Réservé"
    SOLD = "SOLD", "Vendu"
    HIDDEN = "HIDDEN", "Non affiché"


def display_status(lifecycle: str, *, on_hand: int, allocated: int, sold: bool) -> DisplayStatus:
    """§7.2 : PREPARATION → en préparation ; READY, stock 1, allocation 0 → disponible ;
    allocation 1 → réservé ; stock 0 après une vente → vendu ; WITHDRAWN → non affiché."""
    if lifecycle == L.WITHDRAWN:
        return DisplayStatus.HIDDEN
    if allocated >= 1:
        return DisplayStatus.RESERVED
    if lifecycle == L.PREPARATION:
        return DisplayStatus.PREPARATION
    if on_hand >= 1:
        return DisplayStatus.AVAILABLE
    return DisplayStatus.SOLD if sold else DisplayStatus.PREPARATION
