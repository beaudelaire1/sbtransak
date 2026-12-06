"""Paiement en ligne (D-04, BR-43) : session de paiement hébergée, confirmation par webhook signé.

Le retour du navigateur sur la page « merci » n'enregistre rien : seul l'événement signé du prestataire
crée le règlement, une seule fois (clé d'idempotence `stripe:<session>`).
"""

from __future__ import annotations

from decimal import Decimal
from uuid import UUID, uuid4

from django.core import signing
from django.db import IntegrityError, transaction

from apps.billing.models import OnlinePayment, ProviderEvent
from apps.billing.services.invoicing import lock_order
from apps.billing.services.payments import net_paid, record_online_payment
from apps.core import api as core
from apps.core import time
from apps.core.errors import BusinessRuleViolation, GateNotDecided, IntegrationNotConfigured
from apps.core.integrations import GatewayEvent, payment_gateway
from apps.core.usecase import UseCaseContext, use_case
from apps.parties import api as parties
from apps.sales import api as sales

TOKEN_SALT = "billing.payment-link"  # noqa: S105 (sel de signature, pas un secret)
TOKEN_MAX_AGE = 60 * 60 * 24 * 14  # 14 jours
PAYABLE_ONLINE = ("SUBMITTED", "CONFIRMED", "COMPLETED")


def online_payment_available() -> bool:
    return core.is_gate_decided("D-04") and payment_gateway().configured


def payment_token(order_id: UUID) -> str:
    return signing.dumps(str(order_id), salt=TOKEN_SALT, compress=True)


def order_id_from_token(token: str) -> UUID | None:
    try:
        return UUID(signing.loads(token, salt=TOKEN_SALT, max_age=TOKEN_MAX_AGE))
    except signing.BadSignature, ValueError:
        return None


def amount_due_online(order_id: UUID) -> Decimal:
    order = sales.order(order_id)
    return max(order.total - net_paid(order_id), Decimal("0.00"))


@use_case(public=True, audit="billing.online_payment.start")
def start_checkout(ctx: UseCaseContext, *, order_id: UUID, success_url: str, cancel_url: str) -> str:
    """Ouvre une session de paiement pour le reste à payer ; renvoie l'adresse de la page du prestataire."""
    if not core.is_gate_decided("D-04"):
        raise GateNotDecided("D-04")
    gateway = payment_gateway()
    if not gateway.configured:
        raise IntegrationNotConfigured("Paiement en ligne non configuré (D-04).")
    lock_order(order_id)
    order = sales.order(order_id)
    if order.status not in PAYABLE_ONLINE:
        raise BusinessRuleViolation("order_status", "Cette commande ne peut plus être réglée en ligne.")
    due = amount_due_online(order_id)
    if due <= 0:
        raise BusinessRuleViolation("nothing_due", "Cette commande est déjà réglée.")
    _close_open_sessions(gateway, order_id)
    customer = parties.customer(order.customer_id)
    session = gateway.create_checkout(
        reference=str(order_id),
        label=f"Commande {order.number}",
        amount_cents=int(due * 100),
        email=customer.email,
        success_url=success_url,
        cancel_url=cancel_url,
        idempotency_key=f"checkout:{order_id}:{uuid4()}",
    )
    OnlinePayment.objects.create(session_id=session.session_id, order_id=order_id, amount=due)
    ctx.audit(("sales.Order", str(order_id)), session=session.session_id, amount=str(due))
    return session.url


def _close_open_sessions(gateway, order_id: UUID) -> None:
    """Une seule session ouverte par commande : sinon deux onglets permettent de payer deux fois.

    Une session déjà payée (confirmation en route) bloque l'ouverture d'une nouvelle session.
    """
    for online in OnlinePayment.objects.select_for_update().filter(
        order_id=order_id, status=OnlinePayment.Status.OPEN
    ):
        if gateway.close_checkout(online.session_id) == "complete":
            raise BusinessRuleViolation(
                "payment_pending",
                "Un paiement de cette commande vient d'aboutir : sa confirmation arrive dans quelques "
                "instants. Rechargez la page avant de payer à nouveau.",
            )
        OnlinePayment.objects.filter(pk=online.pk).update(
            status=OnlinePayment.Status.EXPIRED, updated_at=time.now()
        )


def receive_webhook(payload: bytes, signature: str) -> str:
    """Vérifie, enregistre et traite un webhook. Renvoie « processed », « duplicate », « ignored »
    ou « anomaly ».

    L'événement est conservé dès réception, puis traité dans une transaction distincte. Un traitement
    en échec laisse l'événement non traité : le renvoi de Stripe le retraite (il n'est déclaré
    « duplicate » qu'une fois traité), et le contrôle d'exploitation alerte au bout de 15 minutes.
    Lève `InvalidSignature` (réponse 400) ou `IntegrationNotConfigured` (réponse 503).
    """
    event = payment_gateway().parse_webhook(payload, signature)
    try:
        with transaction.atomic():
            stored, _ = ProviderEvent.objects.get_or_create(
                provider="stripe",
                event_id=event.event_id,
                defaults={"type": event.type, "payload": event.raw},
            )
    except IntegrityError:  # réception simultanée du même événement
        stored = ProviderEvent.objects.get(provider="stripe", event_id=event.event_id)
    if stored.processed_at:
        return "duplicate"
    return _process(UseCaseContext.system(), event=event, stored_id=stored.pk)


@use_case(public=True, audit="billing.online_payment.webhook")
def _process(ctx: UseCaseContext, *, event: GatewayEvent, stored_id: UUID) -> str:
    stored = ProviderEvent.objects.select_for_update().get(pk=stored_id)
    if stored.processed_at:
        return "duplicate"
    outcome = "ignored"
    online = OnlinePayment.objects.select_for_update().filter(session_id=event.session_id).first()
    if online is not None:
        paid = event.type in ("checkout.session.completed", "checkout.session.async_payment_succeeded")
        if paid and event.payment_status == "paid" and online.payment_id is None:
            amount = Decimal(event.amount_cents) / 100
            if event.currency != "eur" or amount != online.amount:
                # Montant ou devise différents de la session créée : rien n'est enregistré
                # automatiquement. L'événement reste non traité et le contrôle d'exploitation alerte.
                ctx.audit(
                    stored, type=event.type, outcome="anomaly", currency=event.currency, amount=str(amount)
                )
                return "anomaly"
            # Enregistré même si la commande est déjà soldée : l'argent est encaissé. Un éventuel
            # trop-perçu est signalé par le contrôle d'exploitation, pour remboursement.
            payment = record_online_payment(
                ctx,
                order_id=online.order_id,
                amount=amount,
                idempotency_key=f"stripe:{online.session_id}"[:80],
                reference=online.session_id,
            )
            OnlinePayment.objects.filter(pk=online.pk).update(
                status=OnlinePayment.Status.PAID, payment=payment, updated_at=time.now()
            )
            outcome = "processed"
        elif event.type == "checkout.session.expired" and online.status == OnlinePayment.Status.OPEN:
            OnlinePayment.objects.filter(pk=online.pk).update(
                status=OnlinePayment.Status.EXPIRED, updated_at=time.now()
            )
            outcome = "processed"
    stored.processed_at = time.now()
    stored.save(update_fields=["processed_at", "updated_at"])
    ctx.audit(stored, type=event.type, outcome=outcome)
    return outcome
