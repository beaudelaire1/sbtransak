from django.conf import settings
from django.db import models

from apps.core.domain.gates import GATE_MACHINE, GateStatus
from apps.core.fsm import StatefulModel

from .base import StatusChangeBase, VersionedModel


class DecisionGate(StatefulModel, VersionedModel):
    """Verrou de décision métier (SPEC.md §4, D-01 à D-21)."""

    STATE_MACHINE = GATE_MACHINE
    HISTORY_MODEL = "core.DecisionGateStatusChange"

    code = models.CharField(max_length=5, unique=True)
    subject = models.CharField("sujet", max_length=120)
    question = models.TextField()
    default_behaviour = models.TextField("comportement par défaut")
    status = models.CharField(max_length=10, choices=GateStatus.choices, default=GateStatus.PENDING)
    decision = models.TextField(blank=True)
    parameters = models.JSONField(default=dict, blank=True)
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    decided_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "verrou de décision"
        verbose_name_plural = "verrous de décision"
        ordering = ["code"]
        permissions = [("decide_gate", "Trancher un verrou de décision")]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(status__in=GateStatus.values), name="decision_gate_status"
            ),
            models.CheckConstraint(
                condition=models.Q(code__regex=r"^D-[0-9]{2}$"), name="decision_gate_code"
            ),
            models.CheckConstraint(
                condition=models.Q(status="PENDING") | ~models.Q(decision=""),
                name="decision_gate_decided_has_text",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.code} — {self.subject}"


class DecisionGateStatusChange(StatusChangeBase):
    subject = models.ForeignKey(DecisionGate, on_delete=models.PROTECT, related_name="status_changes")

    class Meta(StatusChangeBase.Meta):
        verbose_name = "historique d'un verrou"
