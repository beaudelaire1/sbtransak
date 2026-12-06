"""Machines à états des achats (SPEC §7.9, §7.10)."""

from django.db import models

from apps.core.errors import BusinessRuleViolation
from apps.core.fsm import StateMachine, transition


class OrderStatus(models.TextChoices):
    DRAFT = "DRAFT", "Brouillon"
    SENT = "SENT", "Envoyée"
    PARTIALLY_RECEIVED = "PARTIALLY_RECEIVED", "Reçue en partie"
    RECEIVED = "RECEIVED", "Reçue"
    CLOSED = "CLOSED", "Close"
    CANCELLED = "CANCELLED", "Annulée"


def _has_lines(order, ctx) -> None:
    if not order.lines.exists():
        raise BusinessRuleViolation("order_empty", "Ajoutez au moins une ligne avant l'envoi.")


def _no_receipt(order, ctx) -> None:
    if order.receipts.filter(status="POSTED").exists():
        raise BusinessRuleViolation(
            "order_received", "Une réception a été validée : la commande ne peut plus être annulée."
        )


def _close_reason(order, ctx) -> None:
    if order.status == OrderStatus.PARTIALLY_RECEIVED and not order.close_reason.strip():
        raise BusinessRuleViolation(
            "close_reason", "Indiquez le motif d'abandon du reliquat.", field="close_reason"
        )


S = OrderStatus
ORDER_MACHINE = StateMachine(
    states=tuple(S.values),
    transitions=(
        transition(S.DRAFT, S.SENT, permission="procurement.send_po", guard=_has_lines, name="send"),
        transition(S.SENT, S.PARTIALLY_RECEIVED, name="receive_partial"),  # système
        transition([S.SENT, S.PARTIALLY_RECEIVED], S.RECEIVED, name="receive_all"),  # système
        transition(
            [S.PARTIALLY_RECEIVED, S.RECEIVED],
            S.CLOSED,
            permission="procurement.close_po",
            guard=_close_reason,
            name="close",
        ),
        transition(
            [S.DRAFT, S.SENT], S.CANCELLED, permission="procurement.send_po", guard=_no_receipt, name="cancel"
        ),
    ),
)


class ReceiptStatus(models.TextChoices):
    DRAFT = "DRAFT", "Brouillon"
    POSTED = "POSTED", "Validée"


RECEIPT_MACHINE = StateMachine(
    states=tuple(ReceiptStatus.values),
    # Permission vérifiée par le cas d'usage : un achat direct valide aussi sa réception.
    transitions=(transition(ReceiptStatus.DRAFT, ReceiptStatus.POSTED, name="post"),),
)
