"""Abonnements de `notifications` (SPEC §12). Par nom d'événement, jamais par import de l'émetteur."""

from datetime import timedelta
from typing import Any
from uuid import UUID

from apps.core import api as core
from apps.core import time
from apps.core.events import subscribe
from apps.crm import api as crm
from apps.identity import api as identity
from apps.notifications.models import Notification
from apps.notifications.services.notify import notify
from apps.notifications.services.queue_email import queue_email


def _inquiry_recipients(inquiry) -> list[UUID]:
    """Commercial attribué, sinon responsables commerciaux, sinon direction (SPEC §12)."""
    if inquiry.assigned_to_id:
        return [inquiry.assigned_to_id]
    return identity.user_ids_for_role("RESPONSABLE_COMMERCIAL") or identity.user_ids_for_role("DIRECTION")


ACK_LIMIT_PER_ADDRESS = 3
ACK_WINDOW = timedelta(hours=24)


def _ack_allowed(email: str) -> bool:
    """Au plus 3 accusés de réception par adresse et par 24 heures, quelle que soit l'adresse IP."""
    from apps.notifications.models import EmailMessage

    since = time.now() - ACK_WINDOW
    sent = EmailMessage.objects.filter(
        template="inquiry_ack", to__iexact=email, created_at__gte=since
    ).count()
    return sent < ACK_LIMIT_PER_ADDRESS


@subscribe("crm.inquiry_received.v1")
def on_inquiry_received(payload: dict[str, Any], event_id: UUID) -> None:
    """Accusé de réception au client ; e-mail et notification interne à l'équipe commerciale."""
    inquiry = crm.get_inquiry(UUID(payload["inquiry_id"]))
    business = core.business_info()
    context = {
        "kind_label": inquiry.kind_label,
        "subject": inquiry.subject,
        "message": inquiry.message,
        "party_name": inquiry.party_name,
        "party_email": inquiry.party_email,
        "party_phone": inquiry.party_phone,
        "created_at": inquiry.created_at,
        "inquiry_id": str(inquiry.id),
    }
    if inquiry.party_email and _ack_allowed(inquiry.party_email):
        # Accusé à une adresse non vérifiée : texte fixe uniquement. Ni le nom, ni l'objet, ni le message
        # saisis ne sont recopiés, pour que les formulaires publics ne servent pas de relais de spam.
        queue_email(
            to=inquiry.party_email,
            template="inquiry_ack",
            context={
                "kind_label": inquiry.kind_label,
                "reply_to": [business.public_email] if business.public_email else [],
            },
            dedup_key=f"{event_id}:inquiry_ack:{inquiry.party_email}",
        )
    staff_ids = _inquiry_recipients(inquiry)
    recipients = list(business.inquiry_recipients) or identity.emails_for_role("RESPONSABLE_COMMERCIAL")
    for to in dict.fromkeys(recipients):
        queue_email(
            to=to,
            template="inquiry_team",
            context=context | {"reply_to": [inquiry.party_email] if inquiry.party_email else []},
            dedup_key=f"{event_id}:inquiry_team:{to}",
        )
    notify(
        recipients=staff_ids,
        kind="crm.inquiry_received",
        level=Notification.Level.ACTION,
        title=f"Nouvelle demande : {inquiry.kind_label.lower()} de {inquiry.party_name}",
        body=inquiry.subject or inquiry.message[:200],
        link=f"/gestion/demandes/{inquiry.id}/",
        dedup_key=f"{event_id}:inquiry",
    )


@subscribe("crm.inquiry_assigned.v1")
def on_inquiry_assigned(payload: dict[str, Any], event_id: UUID) -> None:
    """Notification interne au commercial à qui la demande est confiée (CRM-03)."""
    inquiry = crm.get_inquiry(UUID(payload["inquiry_id"]))
    notify(
        recipients=[UUID(payload["assigned_to_id"])],
        kind="crm.inquiry_assigned",
        level=Notification.Level.ACTION,
        title=f"Demande attribuée : {inquiry.kind_label.lower()} de {inquiry.party_name}",
        body=inquiry.subject or inquiry.message[:200],
        link=f"/gestion/demandes/{inquiry.id}/",
        dedup_key=f"{event_id}:assigned",
    )


@subscribe("crm.inquiry_escalated.v1")
def on_inquiry_escalated(payload: dict[str, Any], event_id: UUID) -> None:
    """Demande non traitée dans le délai : responsable commercial, à défaut direction (CRM-04, SPEC §12)."""
    inquiry = crm.get_inquiry(UUID(payload["inquiry_id"]))
    managers = identity.user_ids_for_role("RESPONSABLE_COMMERCIAL") or identity.user_ids_for_role("DIRECTION")
    who = f" (attribuée à {inquiry.assigned_to})" if inquiry.assigned_to else " (non attribuée)"
    notify(
        recipients=managers,
        kind="crm.inquiry_escalated",
        level=Notification.Level.ALERT,
        title=f"Demande sans réponse : {inquiry.party_name}{who}",
        body=inquiry.subject or inquiry.message[:200],
        link=f"/gestion/demandes/{inquiry.id}/",
        dedup_key=f"{event_id}:escalated",
    )


@subscribe("crm.follow_up_due.v1")
def on_follow_up_due(payload: dict[str, Any], event_id: UUID) -> None:
    """Relance échue : notification interne au commercial (SPEC §12)."""
    notify(
        recipients=[UUID(payload["assigned_to_id"])],
        kind="crm.follow_up_due",
        level=Notification.Level.ACTION,
        title="Relance à faire aujourd'hui",
        link="/gestion/relances/",
        dedup_key=f"{event_id}:follow_up",
    )


@subscribe("core.event_quarantined.v1")
def on_event_quarantined(payload: dict[str, Any], event_id: UUID) -> None:
    """Alerte SUPER_ADMIN : une tâche est en quarantaine (SPEC §12)."""
    context = {
        "event_name": payload["event_name"],
        "event_id": payload["event_id"],
        "error": payload.get("error", ""),
    }
    for to in identity.superuser_emails():
        queue_email(
            to=to, template="ops_quarantine", context=context, dedup_key=f"{event_id}:quarantine:{to}"
        )
    notify(
        recipients=identity.superuser_ids(),
        kind="core.event_quarantined",
        level=Notification.Level.ALERT,
        title=f"Événement en quarantaine : {payload['event_name']}",
        body=payload.get("error", "")[:200],
        link="/gestion/supervision/",
        dedup_key=f"{event_id}:quarantine",
    )


@subscribe("core.ops_alert.v1")
def on_ops_alert(payload: dict[str, Any], event_id: UUID) -> None:
    """Alerte d'exploitation (ARCHITECTURE §8.5) : retard de l'outbox, quarantaine, tâches en échec."""
    issues = payload["issues"]
    summary = " · ".join(f"{i['label'].lower()} ({i['count']})" for i in issues)
    for to in identity.superuser_emails():
        queue_email(
            to=to,
            template="ops_alert",
            context={"issues": issues, "summary": summary, "bucket": payload["bucket"]},
            dedup_key=f"{event_id}:ops_alert:{to}",
        )
    notify(
        recipients=identity.superuser_ids(),
        kind="core.ops_alert",
        level=Notification.Level.ALERT,
        title="Alerte d'exploitation",
        body=summary[:200],
        link="/gestion/supervision/",
        dedup_key=f"{event_id}:ops_alert",
    )


@subscribe("identity.staff_invited.v1")
def on_staff_invited(payload: dict[str, Any], event_id: UUID) -> None:
    """Invitation d'un collaborateur : le lien de choix du mot de passe est créé à l'envoi (jamais stocké)."""
    user = identity.get_user_ref(UUID(payload["user_id"]))
    inviter = identity.get_user_ref(UUID(payload["invited_by_id"])) if payload.get("invited_by_id") else None
    queue_email(
        to=user.email,
        template="staff_invite",
        context={
            "full_name": user.full_name,
            "email": user.email,
            "invited_by": inviter.full_name if inviter else "",
            "password_setup_for": str(user.id),
        },
        dedup_key=f"{event_id}:staff_invite:{user.email}",
    )


# --- Ventes et facturation (lot 3, SPEC §12) ----------------------------------------------------


def _money(value) -> str:
    from apps.core.templatetags.sbt import euros

    return euros(value, "2")


def _lines(lines) -> list[dict]:
    return [{"label": x.description, "quantity": x.quantity, "amount": _money(x.total)} for x in lines]


def _totals(doc) -> list[tuple[str, str]]:
    rows = []
    if doc.discount_total:
        rows.append(("Remises", f"−{_money(doc.discount_total)}"))
    if doc.tax_total:
        rows.append(("Dont taxes", _money(doc.tax_total)))
    rows.append(("Total TTC", _money(doc.total)))
    return rows


def _reply_to(business) -> list[str]:
    return [business.public_email] if business.public_email else []


def _payment_url(order_id: UUID) -> str:
    from django.conf import settings
    from django.urls import reverse

    from apps.billing import api as billing

    if not billing.online_payment_available() or billing.amount_due_online(order_id) <= 0:
        return ""
    return settings.SITE_URL + reverse("storefront:payment", args=[billing.payment_token(order_id)])


def _site_url(name: str, *args) -> str:
    from django.conf import settings
    from django.urls import reverse

    return settings.SITE_URL + reverse(name, args=args)


def _sales_team() -> list[UUID]:
    return identity.user_ids_for_role("RESPONSABLE_COMMERCIAL") or identity.user_ids_for_role("DIRECTION")


@subscribe("sales.quote_sent.v1")
def on_quote_sent(payload: dict[str, Any], event_id: UUID) -> None:
    """Devis envoyé au client, PDF figé en pièce jointe (SAL-02, §12)."""
    from apps.parties import api as parties
    from apps.sales import api as sales

    quote = sales.quote(UUID(payload["quote_id"]))
    customer = parties.customer(quote.customer_id)
    if not customer.email:
        return
    version = quote.current
    pdf = sales.quote_pdf(version.id)
    business = core.business_info()
    queue_email(
        to=customer.email,
        template="quote_sent",
        context={
            "number": quote.number,
            "version_no": version.version_no,
            "customer_name": customer.display_name,
            "valid_until": version.valid_until.strftime("%d/%m/%Y"),
            "quote_url": _site_url("account:quote", quote.number),
            "total": _money(version.total),
            "lines": _lines(version.lines),
            "totals": _totals(version),
            "reply_to": _reply_to(business),
            "attachments": [{"file_id": str(pdf.pk), "name": f"Devis-{quote.number}.pdf"}] if pdf else [],
        },
        dedup_key=f"{event_id}:quote_sent",
    )


@subscribe("sales.quote_accepted.v1")
def on_quote_accepted(payload: dict[str, Any], event_id: UUID) -> None:
    notify(
        recipients=_sales_team(),
        kind="sales.quote_accepted",
        level=Notification.Level.ACTION,
        title=f"Devis {payload['number']} accepté",
        body="À convertir en commande.",
        link=f"/gestion/devis/{payload['quote_id']}/",
        dedup_key=f"{event_id}:quote_accepted",
    )


@subscribe("sales.order_confirmed.v1")
def on_order_confirmed(payload: dict[str, Any], event_id: UUID) -> None:
    """Confirmation au client, avec lien de paiement en ligne s'il est activé (D-04)."""
    from apps.billing import api as billing
    from apps.parties import api as parties
    from apps.sales import api as sales

    order = sales.order(UUID(payload["order_id"]))
    customer = parties.customer(order.customer_id)
    if not customer.email:
        return
    balance = order.total - billing.net_paid(order.id)
    queue_email(
        to=customer.email,
        template="order_confirmed",
        context={
            "number": order.number,
            "customer_name": customer.display_name,
            "method": order.fulfillment_method,
            "lines": _lines(order.lines),
            "totals": _totals(order),
            "balance": _money(balance) if balance > 0 else "",
            "payment_url": _payment_url(order.id),
            "reply_to": _reply_to(core.business_info()),
        },
        dedup_key=f"{event_id}:order_confirmed",
    )


@subscribe("sales.order_closed.v1")
def on_order_closed(payload: dict[str, Any], event_id: UUID) -> None:
    from apps.parties import api as parties
    from apps.sales import api as sales

    order = sales.order(UUID(payload["order_id"]))
    customer = parties.customer(order.customer_id)
    if not customer.email or (order.confirmed_at is None and order.submitted_at is None):
        return  # un brouillon annulé n'a jamais été annoncé au client
    queue_email(
        to=customer.email,
        template="order_cancelled",
        context={
            "number": order.number,
            "customer_name": customer.display_name,
            "status_label": order.status_label.lower(),
            "reason": payload.get("reason", ""),
            "reply_to": _reply_to(core.business_info()),
        },
        dedup_key=f"{event_id}:order_cancelled",
    )


@subscribe("sales.fulfillment_ready.v1")
def on_fulfillment_ready(payload: dict[str, Any], event_id: UUID) -> None:
    """Commande prête au retrait ou à la livraison (SAL-13, §12)."""
    from apps.billing import api as billing
    from apps.parties import api as parties
    from apps.sales import api as sales

    f = sales.fulfillment(UUID(payload["fulfillment_id"]))
    order = sales.order(f.order_id)
    customer = parties.customer(order.customer_id)
    if not customer.email:
        return
    balance = order.total - billing.net_paid(order.id)
    queue_email(
        to=customer.email,
        template="fulfillment_ready",
        context={
            "number": order.number,
            "customer_name": customer.display_name,
            "method": order.fulfillment_method,
            "lines": [{"label": d, "quantity": q, "amount": ""} for d, _, q in f.lines],
            "totals": [],
            "balance": _money(balance) if balance > 0 else "",
            "reply_to": _reply_to(core.business_info()),
        },
        dedup_key=f"{event_id}:fulfillment_ready",
    )


@subscribe("billing.invoice_issued.v1")
def on_invoice_issued(payload: dict[str, Any], event_id: UUID) -> None:
    """Facture, acompte ou avoir émis : PDF scellé envoyé au client."""
    from apps.billing import api as billing
    from apps.parties import api as parties

    invoice = billing.invoice(UUID(payload["invoice_id"]))
    customer = parties.customer(invoice.customer_id)
    if not customer.email:
        return
    pdf = billing.invoice_pdf(invoice.id)
    queue_email(
        to=customer.email,
        template="invoice_issued",
        context={
            "kind": invoice.kind,
            "kind_label": invoice.kind_label,
            "number": invoice.number,
            "order_number": invoice.order_number,
            "customer_name": customer.display_name,
            "issue_date": invoice.issue_date.strftime("%d/%m/%Y"),
            "due_date": invoice.due_date.strftime("%d/%m/%Y") if invoice.due_date else "",
            "total": _money(invoice.total),
            "lines": [],
            "totals": _totals(invoice)
            + (
                [("Acomptes déduits", f"−{_money(invoice.deducted_deposits)}")]
                if invoice.deducted_deposits
                else []
            ),
            "outstanding": _money(invoice.outstanding) if invoice.outstanding > 0 else "",
            "payment_url": _payment_url(invoice.order_id),
            "reply_to": _reply_to(core.business_info()),
            "attachments": [{"file_id": str(pdf.pk), "name": f"{invoice.number}.pdf"}] if pdf else [],
        },
        dedup_key=f"{event_id}:invoice_issued",
    )


@subscribe("billing.payment_recorded.v1")
def on_payment_recorded(payload: dict[str, Any], event_id: UUID) -> None:
    """Accusé de règlement au client ; paiement en ligne signalé à l'équipe commerciale."""
    from apps.billing import api as billing
    from apps.parties import api as parties
    from apps.sales import api as sales

    payment = billing.payment(UUID(payload["payment_id"]))
    order = sales.order(payment.order_id)
    customer = parties.customer(order.customer_id)
    balance = order.total - billing.net_paid(order.id)
    if customer.email:
        queue_email(
            to=customer.email,
            template="payment_received",
            context={
                "order_number": order.number,
                "customer_name": customer.display_name,
                "amount": _money(payment.amount),
                "method_label": payment.method_label,
                "received_at": payment.received_at.strftime("%d/%m/%Y"),
                "balance": _money(balance) if balance > 0 else "",
                "reply_to": _reply_to(core.business_info()),
            },
            dedup_key=f"{event_id}:payment_received",
        )
    if payment.reference.startswith("cs_"):
        notify(
            recipients=_sales_team(),
            kind="billing.online_payment",
            level=Notification.Level.INFO,
            title=f"Paiement en ligne reçu : {_money(payment.amount)}",
            body=f"Commande {order.number}",
            link=f"/gestion/commandes/{order.id}/",
            dedup_key=f"{event_id}:online_payment",
        )


@subscribe("sales.order_submitted.v1")
def on_order_submitted(payload: dict[str, Any], event_id: UUID) -> None:
    """Commande en ligne : accusé au client, notification aux commerciaux (§12)."""
    from apps.inventory import api as inventory
    from apps.parties import api as parties
    from apps.sales import api as sales

    order = sales.order(UUID(payload["order_id"]))
    customer = parties.customer(order.customer_id)
    states = inventory.allocation_states([x.allocation_id for x in order.lines])
    deadlines = [s[2] for s in states.values() if s[2]]
    hold_until = min(deadlines) if deadlines else None
    if customer.email:
        from django.utils import timezone

        queue_email(
            to=customer.email,
            template="order_submitted",
            context={
                "number": order.number,
                "customer_name": customer.display_name,
                "lines": _lines(order.lines),
                "totals": _totals(order),
                "hold_until": timezone.localtime(hold_until).strftime("%d/%m/%Y à %H h %M")
                if hold_until
                else "",
                "order_url": _site_url("account:order", order.number),
                "reply_to": _reply_to(core.business_info()),
            },
            dedup_key=f"{event_id}:order_submitted",
        )
    notify(
        recipients=_sales_team(),
        kind="sales.order_submitted",
        level=Notification.Level.ACTION,
        title=f"Commande en ligne {order.number} à confirmer",
        body=f"{customer.display_name} · {_money(order.total)}",
        link=f"/gestion/commandes/{order.id}/",
        dedup_key=f"{event_id}:order_submitted",
    )


@subscribe("inventory.allocation_expired.v1")
def on_allocation_expired(payload: dict[str, Any], event_id: UUID) -> None:
    """Stock d'une commande en ligne libéré faute de confirmation (§12)."""
    from apps.sales import api as sales

    order_id = sales.order_id_for_holder(payload.get("holder", ""))
    if order_id is None:
        return
    order = sales.order(order_id)
    if order.status != "SUBMITTED":
        return
    notify(
        recipients=_sales_team(),
        kind="inventory.allocation_expired",
        level=Notification.Level.ACTION,
        title=f"Réservation échue : commande {order.number}",
        body="Le stock a été libéré. À la confirmation, il sera réalloué s'il est encore disponible.",
        link=f"/gestion/commandes/{order.id}/",
        dedup_key=f"{event_id}:allocation_expired",
    )


@subscribe("sales.withdrawal_requested.v1")
def on_withdrawal_requested(payload: dict[str, Any], event_id: UUID) -> None:
    """SAL-16 : accusé de réception de la rétractation (support durable) et alerte de l'équipe."""
    from datetime import date

    from apps.core import time
    from apps.parties import api as parties
    from apps.sales import api as sales

    order = sales.order(UUID(payload["order_id"]))
    ret = next(r for r in sales.customer_returns(order_id=order.id) if str(r.id) == payload["return_id"])
    customer = parties.customer(order.customer_id)
    if customer.email:
        queue_email(
            to=customer.email,
            template="withdrawal_received",
            context={
                "number": order.number,
                "return_number": ret.number,
                "customer_name": customer.display_name,
                "requested_on": time.business_date().strftime("%d/%m/%Y"),
                "deadline": date.fromisoformat(payload["deadline"]).strftime("%d/%m/%Y"),
                "lines": [{"label": label, "quantity": q, "amount": ""} for _, label, q, _ in ret.lines],
                "totals": [],
                "order_url": _site_url("account:order", order.number),
                "reply_to": _reply_to(core.business_info()),
            },
            dedup_key=f"{event_id}:withdrawal_received",
        )
    notify(
        recipients=_sales_team(),
        kind="sales.withdrawal_requested",
        level=Notification.Level.ACTION,
        title=f"Rétractation : commande {order.number}",
        body=f"{customer.display_name} · dossier {ret.number}. Remboursement sous 14 jours.",
        link="/gestion/retours/",
        dedup_key=f"{event_id}:withdrawal",
    )


@subscribe("catalog.price_changed.v1")
def on_price_changed(payload: dict[str, Any], event_id: UUID) -> None:
    """ACC-04 : baisse de prix d'un favori, aux seuls clients ayant activé les alertes."""
    from decimal import Decimal

    from apps.catalog import api as catalog
    from apps.parties import api as parties

    old, new = Decimal(payload["old_price"]), Decimal(payload["new_price"])
    if new >= old:
        return
    product = catalog.get_product(UUID(payload["product_id"]))
    if not product.is_public:
        return
    route = "storefront:vehicle_detail" if product.kind == "VEHICLE" else "storefront:part_detail"
    for user_id in catalog.users_following(product.id):
        party_id = parties.party_id_for_user(user_id)
        if party_id is None or not parties.current_consent(party_id, "ALERT"):
            continue
        user = identity.get_user_ref(user_id)
        queue_email(
            to=user.email,
            template="favorite_price_drop",
            context={
                "title": product.title,
                "old_price": _money(old),
                "new_price": _money(new),
                "product_url": _site_url(route, product.slug),
                "unsubscribe_url": _site_url("account:profile"),
            },
            dedup_key=f"{event_id}:price_drop:{user_id}",
        )
