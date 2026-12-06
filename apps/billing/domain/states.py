"""Facture, facture d'acompte, avoir (SPEC §7.7) et statuts calculés (§9.4)."""

from __future__ import annotations

from decimal import Decimal

from django.db import models

from apps.core.fsm import StateMachine, transition


class InvoiceStatus(models.TextChoices):
    DRAFT = "DRAFT", "Brouillon"
    ISSUED = "ISSUED", "Émise"
    DISCARDED = "DISCARDED", "Abandonnée"


INVOICE_MACHINE = StateMachine(
    states=tuple(InvoiceStatus.values),
    transitions=(
        transition(
            InvoiceStatus.DRAFT, InvoiceStatus.ISSUED, permission="billing.issue_invoice", name="issue"
        ),
        transition(
            InvoiceStatus.DRAFT, InvoiceStatus.DISCARDED, permission="billing.prepare_invoice", name="discard"
        ),
    ),
)

PAYMENT_STATUS_LABELS = {
    "UNPAID": "Non réglée",
    "PARTIAL": "Réglée en partie",
    "PAID": "Réglée",
    "OVERPAID": "Trop-perçu",
}
INVOICING_STATUS_LABELS = {
    "NOT_INVOICED": "Non facturée",
    "PARTIAL": "Facturée en partie",
    "INVOICED": "Facturée",
}


def payment_status(net_paid: Decimal, total: Decimal) -> str:
    """§9.4 : encaissé net = règlements − remboursements."""
    if net_paid <= 0:
        return "UNPAID"
    if net_paid < total:
        return "PARTIAL"
    return "PAID" if net_paid == total else "OVERPAID"


def invoicing_status(ordered: int, invoiced: int) -> str:
    if invoiced <= 0:
        return "NOT_INVOICED"
    return "INVOICED" if invoiced >= ordered else "PARTIAL"
