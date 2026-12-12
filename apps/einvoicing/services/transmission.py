"""Dépôt sur la plateforme agréée et réception de ses notifications (repris du studio).

Chaque interaction, réussie ou non, est inscrite au journal chaîné. Aucune requête réseau sans
plateforme configurée : `get_pdp_client()` lève alors `IntegrationNotConfigured`.
"""

from __future__ import annotations

import json
import logging
from uuid import UUID

from django.db import transaction

from apps.core.errors import IntegrationNotConfigured
from apps.core.files import read_file
from apps.einvoicing.domain.codelists import LifecycleState, normalize_pdp_state
from apps.einvoicing.models import EInvoiceRecord
from apps.einvoicing.pdp import PDPClient, PDPError, get_pdp_client
from apps.einvoicing.services.lifecycle import record_event
from apps.einvoicing.settings import pdp_provider

log = logging.getLogger(__name__)


class InvalidWebhookSignature(Exception):
    pass


def submit_to_pdp(record_id: UUID, *, client: PDPClient | None = None) -> EInvoiceRecord:
    """Dépose le Factur-X scellé. Idempotent : une facture déjà déposée n'est pas renvoyée."""
    pdp = client or get_pdp_client()
    record = EInvoiceRecord.objects.select_related("file").get(pk=record_id)
    if record.external_id:
        return record
    content = read_file(record.file)
    try:
        submission = pdp.submit_invoice(number=record.number, facturx_pdf=content)
    except PDPError as exc:
        log.warning("Dépôt %s refusé par %s (%s)", record.number, pdp.provider, type(exc).__name__)
        with transaction.atomic():
            record_event(
                record,
                state=LifecycleState.FAILED,
                source=f"pdp.{pdp.provider}.submit",
                payload={
                    "error": type(exc).__name__,
                    "status_code": exc.status_code,
                    "message": str(exc)[:500],
                },
            )
        raise
    with transaction.atomic():
        record = EInvoiceRecord.objects.select_for_update().get(pk=record_id)
        record.provider, record.external_id = pdp.provider, submission.external_id
        record.save(update_fields=["provider", "external_id", "updated_at"])
        record_event(
            record,
            state=normalize_pdp_state(submission.state) or LifecycleState.SUBMITTED,
            source=f"pdp.{pdp.provider}.submit",
            payload={
                "external_id": submission.external_id,
                "accepted_at": submission.accepted_at.isoformat(),
            },
        )
    return record


def receive_webhook(provider: str, body: bytes, signature: str) -> int:
    """Notification signée d'une plateforme. Renvoie le statut HTTP à répondre.

    Signature invalide → `InvalidWebhookSignature`. Facture inconnue ou état non reconnu : 204, pour
    que la plateforme ne renvoie pas indéfiniment.
    """
    if not provider or provider != pdp_provider():
        raise IntegrationNotConfigured(f"Plateforme non configurée : {provider[:20]}.")
    pdp = get_pdp_client(provider)
    if not pdp.verify_webhook_signature(body=body, signature_header=signature):
        raise InvalidWebhookSignature(provider)
    try:
        payload = json.loads(body.decode("utf-8") or "{}")
    except UnicodeDecodeError, json.JSONDecodeError:
        return 400
    if not isinstance(payload, dict):
        return 400
    data = payload.get("data") if isinstance(payload.get("data"), dict) else payload
    record = _resolve(data)
    state = normalize_pdp_state(str(data.get("state") or data.get("status") or ""))
    if record is None or not state:
        log.info("Notification %s ignorée (facture ou état inconnu).", provider)
        return 204
    with transaction.atomic():
        record_event(
            record,
            state=state,
            source=f"pdp.{provider}.webhook",
            payload={
                "event": str(payload.get("event") or payload.get("type") or "")[:60],
                "external_id": record.external_id,
                "reason": str(data.get("reason") or data.get("rejection_reason") or "")[:500],
            },
        )
    return 204


def _resolve(data: dict) -> EInvoiceRecord | None:
    external_id = str(data.get("invoice_id") or data.get("id") or "")
    if external_id:
        record = EInvoiceRecord.objects.filter(external_id=external_id).first()
        if record is not None:
            return record
    number = str(data.get("external_reference") or data.get("number") or "")
    return EInvoiceRecord.objects.filter(number=number).first() if number else None
