"""Facturation et règlements (SPEC §5.12, §6.13, §7.7, §8.5, §8.6)."""

from django.conf import settings
from django.db import models

from apps.billing.domain.states import INVOICE_MACHINE, InvoiceStatus
from apps.core.fsm import StatefulModel
from apps.core.models.base import BaseModel, StatusChangeBase
from apps.core.money import amount_field

METHODS = [
    ("CASH", "Espèces"),
    ("CARD", "Carte"),
    ("TRANSFER", "Virement"),
    ("CHEQUE", "Chèque"),
    ("OTHER", "Autre"),
]


class Invoice(StatefulModel, BaseModel):
    STATE_MACHINE = INVOICE_MACHINE
    HISTORY_MODEL = "billing.InvoiceStatusChange"

    class Kind(models.TextChoices):
        INVOICE = "INVOICE", "Facture"
        DEPOSIT = "DEPOSIT", "Facture d'acompte"
        CREDIT_NOTE = "CREDIT_NOTE", "Avoir"

    kind = models.CharField(max_length=11, choices=Kind.choices)
    number = models.CharField("numéro", max_length=24, unique=True, null=True, blank=True)
    order = models.ForeignKey("sales.Order", on_delete=models.PROTECT, related_name="+")
    customer = models.ForeignKey("parties.Party", on_delete=models.PROTECT, related_name="+")
    credited_invoice = models.ForeignKey(
        "self", on_delete=models.PROTECT, null=True, blank=True, related_name="credit_notes"
    )
    status = models.CharField(max_length=10, choices=InvoiceStatus.choices, default=InvoiceStatus.DRAFT)
    issue_date = models.DateField(null=True, blank=True)
    due_date = models.DateField(null=True, blank=True)
    seller_snapshot = models.JSONField(default=dict, blank=True)
    customer_snapshot = models.JSONField(default=dict, blank=True)
    subtotal = amount_field(default=0)
    discount_total = amount_field(default=0)
    tax_total = amount_field(default=0)
    total = amount_field(default=0)
    deducted_deposits = amount_field(default=0)
    legal_mentions = models.TextField(blank=True)
    reason = models.CharField("motif (avoir)", max_length=300, blank=True)
    source_return_id = models.UUIDField(null=True, blank=True)
    pdf = models.ForeignKey(
        "core.StoredFile", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    pdf_sha256 = models.CharField(max_length=64, blank=True)
    issued_at = models.DateTimeField(null=True, blank=True)
    issued_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, related_name="+"
    )

    class Meta:
        verbose_name = "facture"
        ordering = ["-created_at"]
        permissions = [
            ("view_billing", "Consulter factures et règlements"),
            ("prepare_invoice", "Préparer une facture"),
            ("issue_invoice", "Émettre une facture ou un avoir"),
            ("record_payment", "Encaisser un règlement"),
            ("reverse_payment", "Contre-passer un règlement"),
            ("refund_payment", "Enregistrer un remboursement"),
            ("export_accounting", "Exports comptables"),
        ]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(kind__in=["INVOICE", "DEPOSIT", "CREDIT_NOTE"]), name="invoice_kind"
            ),
            models.CheckConstraint(
                condition=models.Q(status__in=InvoiceStatus.values), name="invoice_status"
            ),
            models.CheckConstraint(
                condition=~models.Q(kind="CREDIT_NOTE") | models.Q(credited_invoice__isnull=False),
                name="credit_note_references_invoice",
            ),
            models.CheckConstraint(
                condition=~models.Q(status="ISSUED")
                | models.Q(number__isnull=False, pdf_sha256__regex=r"^[0-9a-f]{64}$"),
                name="issued_invoice_sealed",
            ),
            models.CheckConstraint(
                condition=models.Q(total__gte=0, deducted_deposits__gte=0), name="invoice_amounts"
            ),
        ]

    def __str__(self) -> str:
        return self.number or f"{self.get_kind_display()} (brouillon)"


class InvoiceStatusChange(StatusChangeBase):
    subject = models.ForeignKey(Invoice, on_delete=models.PROTECT, related_name="status_changes")


class InvoiceLine(BaseModel):
    invoice = models.ForeignKey(Invoice, on_delete=models.CASCADE, related_name="lines")
    order_line = models.ForeignKey(
        "sales.OrderLine", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    credited_line = models.ForeignKey(
        "self", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    description_snapshot = models.CharField(max_length=300)
    sku_snapshot = models.CharField(max_length=40, blank=True)
    quantity = models.PositiveIntegerField()
    unit_price = amount_field()
    discount_amount = amount_field(default=0)
    tax_rate = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    line_net = amount_field()
    line_tax = amount_field(default=0)
    line_total = amount_field()
    position = models.PositiveSmallIntegerField(default=0)

    class Meta:
        verbose_name = "ligne de facture"
        ordering = ["position", "created_at"]
        constraints = [
            models.CheckConstraint(condition=models.Q(quantity__gt=0), name="invoice_line_quantity"),
            models.CheckConstraint(condition=models.Q(line_net__gte=0), name="invoice_line_not_negative"),
        ]


class Payment(BaseModel):
    """Règlement (BIL-06 à BIL-11). Ajout seul ; une erreur se corrige par une contre-passation."""

    order = models.ForeignKey("sales.Order", on_delete=models.PROTECT, related_name="+")
    customer = models.ForeignKey("parties.Party", on_delete=models.PROTECT, related_name="+")
    amount = amount_field()
    method = models.CharField(max_length=8, choices=METHODS)
    received_at = models.DateTimeField()
    reference = models.CharField(max_length=120, blank=True)
    reverses = models.OneToOneField(
        "self", on_delete=models.PROTECT, null=True, blank=True, related_name="reversal"
    )
    reason = models.CharField(max_length=300, blank=True)
    idempotency_key = models.CharField(max_length=80, unique=True)
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )

    class Meta:
        verbose_name = "règlement"
        ordering = ["-received_at"]
        constraints = [
            models.CheckConstraint(condition=~models.Q(amount=0), name="payment_not_zero"),
            models.CheckConstraint(
                condition=models.Q(amount__gt=0, reverses__isnull=True)
                | models.Q(amount__lt=0, reverses__isnull=False),
                name="payment_negative_only_as_reversal",
            ),
            models.CheckConstraint(
                condition=models.Q(method__in=[m for m, _ in METHODS]), name="payment_method"
            ),
        ]


class PaymentAllocation(BaseModel):
    payment = models.ForeignKey(Payment, on_delete=models.PROTECT, related_name="allocations")
    invoice = models.ForeignKey(Invoice, on_delete=models.PROTECT, related_name="allocations")
    amount = amount_field()

    class Meta:
        verbose_name = "affectation de règlement"
        constraints = [models.CheckConstraint(condition=~models.Q(amount=0), name="allocation_not_zero")]


class Refund(BaseModel):
    payment = models.ForeignKey(Payment, on_delete=models.PROTECT, related_name="refunds")
    amount = amount_field()
    method = models.CharField(max_length=8, choices=METHODS)
    reason = models.CharField(max_length=300)
    refunded_at = models.DateTimeField()
    credit_note = models.ForeignKey(
        Invoice, on_delete=models.PROTECT, null=True, blank=True, related_name="refunds"
    )
    idempotency_key = models.CharField(max_length=80, unique=True)
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )

    class Meta:
        verbose_name = "remboursement"
        ordering = ["-refunded_at"]
        constraints = [models.CheckConstraint(condition=models.Q(amount__gt=0), name="refund_positive")]


class OnlinePayment(BaseModel):
    """Session de paiement en ligne (D-04, BR-43). Le règlement n'est créé qu'à la confirmation signée."""

    class Status(models.TextChoices):
        OPEN = "OPEN", "En cours"
        PAID = "PAID", "Payé"
        EXPIRED = "EXPIRED", "Expiré"

    provider = models.CharField(max_length=20, default="stripe")
    session_id = models.CharField(max_length=255, unique=True)
    order = models.ForeignKey("sales.Order", on_delete=models.PROTECT, related_name="+")
    amount = amount_field()
    status = models.CharField(max_length=8, choices=Status.choices, default=Status.OPEN)
    payment = models.OneToOneField(Payment, on_delete=models.PROTECT, null=True, blank=True, related_name="+")

    class Meta:
        verbose_name = "paiement en ligne"
        ordering = ["-created_at"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(status__in=["OPEN", "PAID", "EXPIRED"]), name="online_payment_status"
            ),
            models.CheckConstraint(condition=models.Q(amount__gt=0), name="online_payment_amount"),
        ]


class ProviderEvent(BaseModel):
    """Événement brut reçu d'un prestataire de paiement, signature vérifiée (ARCHITECTURE.md §5.14).

    Unique par identifiant du prestataire : un webhook rejoué n'est traité qu'une fois.
    """

    provider = models.CharField(max_length=20)
    event_id = models.CharField(max_length=255)
    type = models.CharField(max_length=80)
    payload = models.JSONField()
    processed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "événement de paiement"
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["provider", "event_id"], name="provider_event_unique"),
        ]
