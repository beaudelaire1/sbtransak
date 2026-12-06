"""Allocation (SPEC §7.6) et motifs d'ajustement (STK-05)."""

from django.db import models

from apps.core.fsm import StateMachine, transition


class AllocationStatus(models.TextChoices):
    ACTIVE = "ACTIVE", "Active"
    CONSUMED = "CONSUMED", "Consommée"
    RELEASED = "RELEASED", "Libérée"
    EXPIRED = "EXPIRED", "Expirée"


A = AllocationStatus
ALLOCATION_MACHINE = StateMachine(
    states=tuple(A.values),
    transitions=(
        transition(A.ACTIVE, A.CONSUMED, name="consume"),
        transition(A.ACTIVE, A.RELEASED, name="release"),
        transition(A.ACTIVE, A.EXPIRED, name="expire"),
    ),
)


class AdjustmentReason(models.TextChoices):
    INITIAL = "INITIAL", "Stock initial"
    INVENTORY = "INVENTORY", "Inventaire"
    BREAKAGE = "BREAKAGE", "Casse"
    LOSS = "LOSS", "Perte ou vol"
    ENTRY_ERROR = "ENTRY_ERROR", "Erreur de saisie"


class CountStatus(models.TextChoices):
    OPEN = "OPEN", "En cours"
    VALIDATED = "VALIDATED", "Validé"
    CANCELLED = "CANCELLED", "Annulé"


COUNT_MACHINE = StateMachine(
    states=tuple(CountStatus.values),
    transitions=(
        transition(
            CountStatus.OPEN, CountStatus.VALIDATED, permission="inventory.adjust_stock", name="validate"
        ),
        transition(
            CountStatus.OPEN, CountStatus.CANCELLED, permission="inventory.adjust_stock", name="cancel"
        ),
    ),
)
