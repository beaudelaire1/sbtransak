"""Prospects, interactions et relances (SPEC §6.11, CRM-05 à CRM-09)."""

from django.conf import settings
from django.db import models

from apps.core.fsm import StatefulModel
from apps.core.models.base import BaseModel, StatusChangeBase, VersionedModel
from apps.core.money import amount_field
from apps.crm.domain.states import FOLLOW_UP_MACHINE, LEAD_MACHINE, FollowUpStatus, LeadStatus


class Lead(StatefulModel, VersionedModel):
    STATE_MACHINE = LEAD_MACHINE
    HISTORY_MODEL = "crm.LeadStatusChange"

    party = models.ForeignKey("parties.Party", on_delete=models.PROTECT, related_name="+")
    title = models.CharField("besoin", max_length=160)
    status = models.CharField(max_length=6, choices=LeadStatus.choices, default=LeadStatus.OPEN)
    assigned_to = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    estimated_value = amount_field(verbose_name="valeur estimée", null=True, blank=True)
    product = models.ForeignKey(
        "catalog.Product", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    lost_reason = models.CharField("motif de perte", max_length=300, blank=True)
    closed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "prospect"
        ordering = ["-created_at"]
        permissions = [("manage_leads", "Gérer les prospects, interactions et relances")]
        constraints = [
            models.CheckConstraint(condition=models.Q(status__in=LeadStatus.values), name="lead_status"),
            models.CheckConstraint(
                condition=~models.Q(status="LOST") | ~models.Q(lost_reason=""), name="lead_lost_has_reason"
            ),
            models.CheckConstraint(
                condition=models.Q(estimated_value__isnull=True) | models.Q(estimated_value__gte=0),
                name="lead_value_positive",
            ),
        ]
        indexes = [models.Index(fields=["status", "assigned_to"])]

    def __str__(self) -> str:
        return self.title


class LeadStatusChange(StatusChangeBase):
    subject = models.ForeignKey(Lead, on_delete=models.PROTECT, related_name="status_changes")

    class Meta(StatusChangeBase.Meta):
        verbose_name = "historique d'un prospect"


class Interaction(BaseModel):
    class Kind(models.TextChoices):
        CALL = "CALL", "Appel"
        EMAIL = "EMAIL", "E-mail"
        VISIT = "VISIT", "Visite"
        MESSAGE = "MESSAGE", "Message"
        NOTE = "NOTE", "Note"

    party = models.ForeignKey("parties.Party", on_delete=models.PROTECT, related_name="+")
    lead = models.ForeignKey(
        Lead, on_delete=models.PROTECT, null=True, blank=True, related_name="interactions"
    )
    inquiry = models.ForeignKey(
        "crm.Inquiry", on_delete=models.PROTECT, null=True, blank=True, related_name="interactions"
    )
    kind = models.CharField(max_length=8, choices=Kind.choices)
    content = models.TextField()
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    occurred_at = models.DateTimeField()

    class Meta:
        verbose_name = "interaction"
        ordering = ["-occurred_at"]


class FollowUp(StatefulModel, BaseModel):
    STATE_MACHINE = FOLLOW_UP_MACHINE
    HISTORY_MODEL = "crm.FollowUpStatusChange"

    party = models.ForeignKey("parties.Party", on_delete=models.PROTECT, related_name="+")
    lead = models.ForeignKey(Lead, on_delete=models.PROTECT, null=True, blank=True, related_name="follow_ups")
    assigned_to = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    due_at = models.DateTimeField("échéance")
    status = models.CharField(max_length=10, choices=FollowUpStatus.choices, default=FollowUpStatus.TODO)
    notes = models.CharField(max_length=300, blank=True)
    reminded_at = models.DateTimeField(null=True, blank=True)
    done_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "relance"
        ordering = ["due_at"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(status__in=FollowUpStatus.values), name="follow_up_status"
            )
        ]
        indexes = [
            models.Index(
                fields=["assigned_to", "due_at"], name="follow_up_todo_idx", condition=models.Q(status="TODO")
            )
        ]


class FollowUpStatusChange(StatusChangeBase):
    subject = models.ForeignKey(FollowUp, on_delete=models.PROTECT, related_name="status_changes")

    class Meta(StatusChangeBase.Meta):
        verbose_name = "historique d'une relance"
