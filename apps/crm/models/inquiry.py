from django.conf import settings
from django.db import models

from apps.core.fsm import StatefulModel
from apps.core.models.base import BaseModel, StatusChangeBase
from apps.crm.domain.states import INQUIRY_MACHINE, InquiryOutcome, InquiryStatus


class Inquiry(StatefulModel, BaseModel):
    """Demande entrante (SPEC §6.11, CRM-01 à CRM-04)."""

    STATE_MACHINE = INQUIRY_MACHINE
    HISTORY_MODEL = "crm.InquiryStatusChange"

    class Kind(models.TextChoices):
        INFORMATION = "INFORMATION", "Renseignement"
        QUOTE_REQUEST = "QUOTE_REQUEST", "Demande de devis"
        RESERVATION_REQUEST = "RESERVATION_REQUEST", "Demande de réservation"
        CALLBACK = "CALLBACK", "Demande de rappel"
        CONTACT = "CONTACT", "Contact"

    class Channel(models.TextChoices):
        WEB = "WEB", "Site web"
        PHONE = "PHONE", "Téléphone"
        WALK_IN = "WALK_IN", "Comptoir"
        EMAIL = "EMAIL", "E-mail"
        SOCIAL = "SOCIAL", "Réseaux sociaux"

    kind = models.CharField(max_length=20, choices=Kind.choices)
    party = models.ForeignKey("parties.Party", on_delete=models.PROTECT, related_name="+")
    channel = models.CharField(max_length=10, choices=Channel.choices)
    subject = models.CharField("objet", max_length=120, blank=True)
    message = models.TextField()
    status = models.CharField(max_length=12, choices=InquiryStatus.choices, default=InquiryStatus.NEW)
    assigned_to = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    outcome = models.CharField(max_length=15, choices=InquiryOutcome.choices, blank=True)
    source_ip = models.GenericIPAddressField(null=True, blank=True)
    consent_snapshot = models.JSONField(default=dict, blank=True)
    product = models.ForeignKey(
        "catalog.Product", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    lead = models.ForeignKey(
        "crm.Lead", on_delete=models.PROTECT, null=True, blank=True, related_name="inquiries"
    )
    first_response_at = models.DateTimeField("première réponse", null=True, blank=True)
    escalated_at = models.DateTimeField("remontée au responsable", null=True, blank=True)

    class Meta:
        verbose_name = "demande"
        ordering = ["-created_at"]
        permissions = [("view_all_inquiries", "Voir toutes les demandes, attribuées ou non")]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(status__in=InquiryStatus.values), name="inquiry_status"
            ),
            models.CheckConstraint(
                condition=~models.Q(status="CLOSED") | ~models.Q(outcome=""),
                name="inquiry_closed_has_outcome",
            ),
        ]
        indexes = [models.Index(fields=["status", "assigned_to"])]

    def __str__(self) -> str:
        return f"{self.get_kind_display()} du {self.created_at:%d/%m/%Y}"


class InquiryStatusChange(StatusChangeBase):
    subject = models.ForeignKey(Inquiry, on_delete=models.PROTECT, related_name="status_changes")

    class Meta(StatusChangeBase.Meta):
        verbose_name = "historique d'une demande"
