"""Catalogue des e-mails : code → objet et gabarits (texte et HTML)."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class EmailTemplate:
    subject: str
    text: str
    html: str


EMAILS: dict[str, EmailTemplate] = {
    "inquiry_ack": EmailTemplate(
        subject="Nous avons bien reçu votre demande",
        text="notifications/email/inquiry_ack.txt",
        html="notifications/email/inquiry_ack.html",
    ),
    "inquiry_team": EmailTemplate(
        subject="Nouvelle demande : {kind_label}",
        text="notifications/email/inquiry_team.txt",
        html="notifications/email/inquiry_team.html",
    ),
    "staff_invite": EmailTemplate(
        subject="Votre accès à la gestion {business_name}",
        text="notifications/email/staff_invite.txt",
        html="notifications/email/staff_invite.html",
    ),
    "ops_quarantine": EmailTemplate(
        subject="[Exploitation] Événement en quarantaine : {event_name}",
        text="notifications/email/ops_quarantine.txt",
        html="notifications/email/ops_quarantine.html",
    ),
    "ops_alert": EmailTemplate(
        subject="[Exploitation] Alerte : {summary}",
        text="notifications/email/ops_alert.txt",
        html="notifications/email/ops_alert.html",
    ),
    "quote_sent": EmailTemplate(
        subject="Votre devis {number}",
        text="notifications/email/quote_sent.txt",
        html="notifications/email/quote_sent.html",
    ),
    "order_confirmed": EmailTemplate(
        subject="Commande {number} confirmée",
        text="notifications/email/order_confirmed.txt",
        html="notifications/email/order_confirmed.html",
    ),
    "order_cancelled": EmailTemplate(
        subject="Commande {number} {status_label}",
        text="notifications/email/order_cancelled.txt",
        html="notifications/email/order_cancelled.html",
    ),
    "fulfillment_ready": EmailTemplate(
        subject="Votre commande {number} est prête",
        text="notifications/email/fulfillment_ready.txt",
        html="notifications/email/fulfillment_ready.html",
    ),
    "invoice_issued": EmailTemplate(
        subject="{kind_label} {number}",
        text="notifications/email/invoice_issued.txt",
        html="notifications/email/invoice_issued.html",
    ),
    "payment_received": EmailTemplate(
        subject="Règlement reçu pour la commande {order_number}",
        text="notifications/email/payment_received.txt",
        html="notifications/email/payment_received.html",
    ),
    "order_submitted": EmailTemplate(
        subject="Commande {number} reçue",
        text="notifications/email/order_submitted.txt",
        html="notifications/email/order_submitted.html",
    ),
    "withdrawal_received": EmailTemplate(
        subject="Rétractation enregistrée, commande {number}",
        text="notifications/email/withdrawal_received.txt",
        html="notifications/email/withdrawal_received.html",
    ),
    "favorite_price_drop": EmailTemplate(
        subject="Baisse de prix : {title}",
        text="notifications/email/favorite_price_drop.txt",
        html="notifications/email/favorite_price_drop.html",
    ),
}
