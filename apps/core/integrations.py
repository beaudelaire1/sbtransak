"""Ports d'intégration et adaptateurs (ARCHITECTURE.md §5.14).

Chaque port a une implémentation `Unconfigured` qui lève
`IntegrationNotConfigured`. Aucune intégration n'est simulée.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from django.conf import settings
from django.core.mail import EmailMultiAlternatives

from apps.core.errors import IntegrationNotConfigured


@dataclass(frozen=True, slots=True)
class OutgoingEmail:
    to: list[str]
    subject: str
    text: str
    html: str | None = None
    reply_to: list[str] | None = None
    attachments: list[tuple[str, bytes, str]] | None = None  # (nom, contenu, type MIME)


class EmailSender(Protocol):
    def send(self, message: OutgoingEmail) -> str: ...


class DjangoEmailSender:
    """Envoi par le backend e-mail de Django (SMTP du prestataire en production, Mailpit en local)."""

    def send(self, message: OutgoingEmail) -> str:
        mail = EmailMultiAlternatives(
            subject=message.subject, body=message.text, to=message.to, reply_to=message.reply_to
        )
        if message.html:
            mail.attach_alternative(message.html, "text/html")
        for name, content, mime_type in message.attachments or ():
            mail.attach(name, content, mime_type)
        mail.send(fail_silently=False)
        return mail.extra_headers.get("Message-ID", "")


class UnconfiguredEmailSender:
    def send(self, message: OutgoingEmail) -> str:
        raise IntegrationNotConfigured("Aucun prestataire d'e-mail configuré.")


@dataclass(frozen=True, slots=True)
class CheckoutSession:
    """Session de paiement intégrée : le `client_secret` initialise le formulaire de carte dans notre page."""

    session_id: str
    client_secret: str


@dataclass(frozen=True, slots=True)
class GatewayEvent:
    """Événement du prestataire, signature vérifiée."""

    event_id: str
    type: str
    session_id: str
    payment_status: str
    amount_cents: int
    reference: str
    raw: dict
    currency: str = ""


class PaymentGateway(Protocol):
    configured: bool

    def create_checkout(
        self, *, reference: str, label: str, amount_cents: int, email: str, return_url: str,
        idempotency_key: str,
    ) -> CheckoutSession: ...  # fmt: skip

    def parse_webhook(self, payload: bytes, signature: str) -> GatewayEvent: ...

    def close_checkout(self, session_id: str) -> str: ...


class UnconfiguredPaymentGateway:
    configured = False

    def create_checkout(self, **kwargs) -> CheckoutSession:
        raise IntegrationNotConfigured("Paiement en ligne non configuré (D-04).")

    def parse_webhook(self, payload: bytes, signature: str) -> GatewayEvent:
        raise IntegrationNotConfigured("Paiement en ligne non configuré (D-04).")

    def close_checkout(self, session_id: str) -> str:
        raise IntegrationNotConfigured("Paiement en ligne non configuré (D-04).")


class InvalidSignature(Exception):
    """Webhook dont la signature ou l'horodatage n'est pas valide."""


class StripeGateway:
    """Stripe Checkout en mode intégré (`ui_mode=elements`, API HTTP sans SDK). Montants en centimes d'euro.

    Le formulaire de carte (Payment Element) s'affiche dans notre page de paiement, à la charte du site ;
    les données de carte vont directement du navigateur à Stripe, jamais à notre serveur.

    Le règlement n'est jamais créé au retour du navigateur : seul le webhook signé fait foi (BR-43).
    """

    configured = True
    API = "https://api.stripe.com/v1"
    API_VERSION = "2026-11-18.endive"  # version figée ; Stripe.js chargé depuis js.stripe.com/endive/
    TOLERANCE_SECONDS = 300

    def __init__(self, secret_key: str, webhook_secret: str) -> None:
        self._key = secret_key
        self._webhook_secret = webhook_secret

    def create_checkout(
        self, *, reference: str, label: str, amount_cents: int, email: str, return_url: str,
        idempotency_key: str,
    ) -> CheckoutSession:  # fmt: skip
        import requests

        data = {
            "mode": "payment",
            "ui_mode": "elements",
            "return_url": return_url,
            "client_reference_id": reference,
            "metadata[reference]": reference,
            "payment_intent_data[metadata][reference]": reference,
            "line_items[0][quantity]": "1",
            "line_items[0][price_data][currency]": "eur",
            "line_items[0][price_data][unit_amount]": str(amount_cents),
            "line_items[0][price_data][product_data][name]": label[:250],
            "payment_method_types[0]": "card",
        }
        if email:
            data["customer_email"] = email
        response = requests.post(
            f"{self.API}/checkout/sessions",
            data=data,
            auth=(self._key, ""),
            headers={"Idempotency-Key": idempotency_key, "Stripe-Version": self.API_VERSION},
            timeout=15,
        )
        if response.status_code >= 400:
            raise IntegrationNotConfigured(
                f"Stripe a refusé la session de paiement ({response.status_code})."
            )
        body = response.json()
        return CheckoutSession(session_id=body["id"], client_secret=body["client_secret"])

    def close_checkout(self, session_id: str) -> str:
        """Ferme une session encore ouverte. Renvoie son état final : « expired » ou « complete ».

        Une session déjà payée ne peut pas être fermée : Stripe refuse, et l'état lu fait foi.
        """
        import requests

        expired = requests.post(
            f"{self.API}/checkout/sessions/{session_id}/expire", auth=(self._key, ""), timeout=15
        )
        if expired.status_code < 400:
            return "expired"
        current = requests.get(f"{self.API}/checkout/sessions/{session_id}", auth=(self._key, ""), timeout=15)
        if current.status_code >= 400:
            raise IntegrationNotConfigured(f"Stripe : session de paiement illisible ({current.status_code}).")
        return current.json().get("status", "")

    def parse_webhook(self, payload: bytes, signature: str) -> GatewayEvent:
        import hashlib
        import hmac
        import json
        import time as _time

        parts: dict[str, list[str]] = {}
        for item in (signature or "").split(","):
            key, _, value = item.strip().partition("=")
            parts.setdefault(key, []).append(value)
        try:
            timestamp = int(parts.get("t", [""])[0])
        except ValueError as exc:
            raise InvalidSignature("horodatage absent") from exc
        if abs(_time.time() - timestamp) > self.TOLERANCE_SECONDS:
            raise InvalidSignature("horodatage hors tolérance")
        expected = hmac.new(
            self._webhook_secret.encode(), f"{timestamp}.".encode() + payload, hashlib.sha256
        ).hexdigest()
        if not any(hmac.compare_digest(expected, candidate) for candidate in parts.get("v1", [])):
            raise InvalidSignature("signature invalide")
        event = json.loads(payload)
        obj = event.get("data", {}).get("object", {})
        return GatewayEvent(
            event_id=event["id"],
            type=event["type"],
            session_id=obj.get("id", ""),
            payment_status=obj.get("payment_status", ""),
            amount_cents=int(obj.get("amount_total") or 0),
            reference=obj.get("client_reference_id") or obj.get("metadata", {}).get("reference", ""),
            raw=event,
            currency=(obj.get("currency") or "").lower(),
        )


def payment_gateway() -> PaymentGateway:
    key = getattr(settings, "STRIPE_SECRET_KEY", "")
    secret = getattr(settings, "STRIPE_WEBHOOK_SECRET", "")
    publishable = getattr(settings, "STRIPE_PUBLISHABLE_KEY", "")
    if key and secret and publishable:
        return StripeGateway(key, secret)
    return UnconfiguredPaymentGateway()


class UnconfiguredVehicleDataProvider:
    def lookup_plate(self, plate: str):
        raise IntegrationNotConfigured("Recherche par immatriculation non configurée.")


def email_sender() -> EmailSender:
    if not getattr(settings, "EMAIL_CONFIGURED", False):
        return UnconfiguredEmailSender()
    return DjangoEmailSender()


# --- Vérification anti-robot (Cloudflare Turnstile) -------------------------------------------------


class HumanVerifier(Protocol):
    enabled: bool

    def verify(self, token: str, remote_ip: str | None) -> bool: ...


class DisabledHumanVerifier:
    """Sans clés Turnstile : la protection repose sur le champ piège et les limites de débit."""

    enabled = False
    site_key = ""

    def verify(self, token: str, remote_ip: str | None) -> bool:
        return True


class TurnstileVerifier:
    """Validation côté serveur d'un jeton Turnstile (à usage unique, valable 5 minutes).

    Refus : jeton absent, trop long, rejeté par Cloudflare ou émis pour un autre domaine.
    Panne de Cloudflare (réseau, 5xx, `internal-error`) après une nouvelle tentative : la demande passe,
    avec un avertissement journalisé. Un formulaire de contact bloqué ferait perdre des clients ; le
    champ piège et les limites de débit restent actifs.
    """

    URL = "https://challenges.cloudflare.com/turnstile/v0/siteverify"
    enabled = True

    def __init__(self, site_key: str, secret_key: str) -> None:
        self.site_key = site_key
        self._secret = secret_key

    def verify(self, token: str, remote_ip: str | None) -> bool:
        import logging
        import uuid

        import requests

        logger = logging.getLogger("apps.core.turnstile")
        if not token or len(token) > 2048:
            return False
        data = {"secret": self._secret, "response": token, "idempotency_key": str(uuid.uuid4())}
        if remote_ip:
            data["remoteip"] = remote_ip
        for _attempt in range(2):
            try:
                response = requests.post(self.URL, data=data, timeout=5)
                result = response.json() if response.status_code < 500 else None
            except requests.RequestException, ValueError:
                result = None
            if result is not None and "internal-error" not in result.get("error-codes", []):
                break
        else:
            logger.warning("Turnstile indisponible : demande acceptée sans vérification")
            return True
        if not result.get("success"):
            return False
        from django.http.request import validate_host

        return validate_host(result.get("hostname", ""), settings.ALLOWED_HOSTS)


def human_verifier() -> HumanVerifier:
    site_key = getattr(settings, "TURNSTILE_SITE_KEY", "")
    secret = getattr(settings, "TURNSTILE_SECRET_KEY", "")
    if site_key and secret:
        return TurnstileVerifier(site_key, secret)
    return DisabledHumanVerifier()
