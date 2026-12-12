"""Machines à états des ventes (SPEC §7.3, §7.4, §7.5, §7.8)."""

from __future__ import annotations

from django.db import models

from apps.core.fsm import StateMachine, transition


class QuoteStatus(models.TextChoices):
    DRAFT = "DRAFT", "Brouillon"
    SENT = "SENT", "Envoyé"
    ACCEPTED = "ACCEPTED", "Accepté"
    DECLINED = "DECLINED", "Refusé"
    EXPIRED = "EXPIRED", "Expiré"
    CONVERTED = "CONVERTED", "Converti en commande"


QUOTE_MACHINE = StateMachine(
    states=tuple(QuoteStatus.values),
    transitions=(
        transition(QuoteStatus.DRAFT, QuoteStatus.SENT, permission="sales.send_quote", name="send"),
        # Acceptation : client propriétaire (lot 4) ou `sales.record_acceptance`, vérifié par le cas d'usage.
        transition(QuoteStatus.SENT, QuoteStatus.ACCEPTED, name="accept"),
        transition(QuoteStatus.SENT, QuoteStatus.DECLINED, name="decline"),
        transition(QuoteStatus.SENT, QuoteStatus.EXPIRED, name="expire"),
        transition(
            [QuoteStatus.SENT, QuoteStatus.DECLINED, QuoteStatus.EXPIRED],
            QuoteStatus.DRAFT,
            permission="sales.send_quote",
            name="revise",
        ),
        transition(
            QuoteStatus.ACCEPTED, QuoteStatus.CONVERTED, permission="sales.create_order", name="convert"
        ),
    ),
)


class OrderStatus(models.TextChoices):
    DRAFT = "DRAFT", "Brouillon"
    SUBMITTED = "SUBMITTED", "À confirmer"
    CONFIRMED = "CONFIRMED", "Confirmée"
    REJECTED = "REJECTED", "Rejetée"
    COMPLETED = "COMPLETED", "Terminée"
    CANCELLED = "CANCELLED", "Annulée"


ORDER_MACHINE = StateMachine(
    states=tuple(OrderStatus.values),
    transitions=(
        # Commande en ligne (§7.4 « — → SUBMITTED ») : créée et soumise dans la même transaction par
        # le cas d'usage du client ; aucun écran de gestion ne propose cette transition.
        transition(OrderStatus.DRAFT, OrderStatus.SUBMITTED, name="submit"),
        transition(
            OrderStatus.DRAFT, OrderStatus.CONFIRMED, permission="sales.confirm_order", name="confirm"
        ),
        transition(
            OrderStatus.SUBMITTED, OrderStatus.CONFIRMED, permission="sales.confirm_order", name="confirm"
        ),
        transition(
            OrderStatus.SUBMITTED, OrderStatus.REJECTED, permission="sales.confirm_order", name="reject"
        ),
        transition(OrderStatus.CONFIRMED, OrderStatus.COMPLETED, name="complete"),
        # Annulation : `sales.cancel_order` (ou le client pour une commande soumise),
        # vérifié par le cas d'usage.
        transition([OrderStatus.DRAFT, OrderStatus.SUBMITTED], OrderStatus.CANCELLED, name="cancel"),
        transition(
            OrderStatus.CONFIRMED,
            OrderStatus.CANCELLED,
            permission="sales.cancel_confirmed_order",
            name="cancel_confirmed",
        ),
    ),
)


class FulfillmentStatus(models.TextChoices):
    PLANNED = "PLANNED", "En préparation"
    READY = "READY", "Prête"
    HANDED_OVER = "HANDED_OVER", "Remise au client"
    CANCELLED = "CANCELLED", "Annulée"


FULFILLMENT_MACHINE = StateMachine(
    states=tuple(FulfillmentStatus.values),
    transitions=(
        transition(
            FulfillmentStatus.PLANNED,
            FulfillmentStatus.READY,
            permission="sales.prepare_fulfillment",
            name="ready",
        ),
        transition(
            [FulfillmentStatus.PLANNED, FulfillmentStatus.READY],
            FulfillmentStatus.HANDED_OVER,
            permission="sales.hand_over",
            name="hand_over",
        ),
        transition(
            [FulfillmentStatus.PLANNED, FulfillmentStatus.READY],
            FulfillmentStatus.CANCELLED,
            permission="sales.prepare_fulfillment",
            name="cancel",
        ),
    ),
)


class ReturnStatus(models.TextChoices):
    REQUESTED = "REQUESTED", "Demandé"
    RECEIVED = "RECEIVED", "Reçu"
    CLOSED = "CLOSED", "Clos"
    REFUSED = "REFUSED", "Refusé"


RETURN_MACHINE = StateMachine(
    states=tuple(ReturnStatus.values),
    transitions=(
        transition(
            ReturnStatus.REQUESTED, ReturnStatus.RECEIVED, permission="sales.manage_returns", name="receive"
        ),
        transition(
            ReturnStatus.RECEIVED, ReturnStatus.CLOSED, permission="sales.manage_returns", name="close"
        ),
        transition(
            ReturnStatus.REQUESTED, ReturnStatus.REFUSED, permission="sales.manage_returns", name="refuse"
        ),
    ),
)
