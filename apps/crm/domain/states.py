"""Machine à états d'une demande (SPEC §7.11)."""

from django.db import models

from apps.core.errors import BusinessRuleViolation
from apps.core.fsm import StateMachine, transition


class InquiryStatus(models.TextChoices):
    NEW = "NEW", "Nouvelle"
    ASSIGNED = "ASSIGNED", "Attribuée"
    IN_PROGRESS = "IN_PROGRESS", "En cours"
    CLOSED = "CLOSED", "Close"


class InquiryOutcome(models.TextChoices):
    CONVERTED = "CONVERTED", "Convertie"
    ANSWERED = "ANSWERED", "Répondue"
    NO_FOLLOW_UP = "NO_FOLLOW_UP", "Sans suite"
    SPAM = "SPAM", "Indésirable"


def _outcome_required(inquiry, ctx) -> None:
    if not inquiry.outcome:
        raise BusinessRuleViolation("outcome_required", "Indiquez l'issue de la demande.", field="outcome")


S = InquiryStatus
INQUIRY_MACHINE = StateMachine(
    states=tuple(S.values),
    transitions=(
        # Permission vérifiée par le cas d'usage : l'attribution automatique (CRM-03)
        # est faite par le système.
        transition(S.NEW, S.ASSIGNED, name="assign"),
        transition(S.ASSIGNED, S.IN_PROGRESS, permission="crm.change_inquiry", name="start"),
        transition(
            [S.NEW, S.ASSIGNED, S.IN_PROGRESS],
            S.CLOSED,
            permission="crm.change_inquiry",
            guard=_outcome_required,
            name="close",
        ),
    ),
)


class LeadStatus(models.TextChoices):
    OPEN = "OPEN", "Ouvert"
    WON = "WON", "Gagné"
    LOST = "LOST", "Perdu"


def _lost_reason_required(lead, ctx) -> None:
    if not lead.lost_reason.strip():
        raise BusinessRuleViolation("lost_reason", "Indiquez le motif de perte.", field="lost_reason")


LEAD_MACHINE = StateMachine(
    states=tuple(LeadStatus.values),
    transitions=(
        transition(LeadStatus.OPEN, LeadStatus.WON, name="win"),  # automatique : commande confirmée (CRM-08)
        transition(
            LeadStatus.OPEN,
            LeadStatus.LOST,
            permission="crm.manage_leads",
            guard=_lost_reason_required,
            name="lose",
        ),
        transition(LeadStatus.LOST, LeadStatus.OPEN, permission="crm.manage_leads", name="reopen"),
    ),
)


class FollowUpStatus(models.TextChoices):
    TODO = "TODO", "À faire"
    DONE = "DONE", "Faite"
    CANCELLED = "CANCELLED", "Annulée"


# Permission `crm.manage_leads` vérifiée par les cas d'usage : une clôture de prospect
# (y compris automatique, CRM-08) annule les relances ouvertes en cascade.
FOLLOW_UP_MACHINE = StateMachine(
    states=tuple(FollowUpStatus.values),
    transitions=(
        transition(FollowUpStatus.TODO, FollowUpStatus.DONE, name="complete"),
        transition(FollowUpStatus.TODO, FollowUpStatus.CANCELLED, name="cancel"),
    ),
)
