"""Façade publique du module `einvoicing`.

Seul point d'entrée autorisé pour les autres modules (règle R2). La facturation construit un `EInvoice`
(document figé), obtient le PDF Factur-X avec `build_facturx`, le scelle, puis l'enregistre avec
`register_issued` dans la même transaction.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from apps.einvoicing.builders.cii import EInvoiceError, build_cii_xml
from apps.einvoicing.builders.facturx import FACTURX_FILENAME, extract_facturx_xml
from apps.einvoicing.conformity import ConformityReport, check_invoice
from apps.einvoicing.domain.codelists import InvoiceTypeCode, LifecycleState
from apps.einvoicing.domain.document import EInvoice, EInvoiceLine, PostalAddress, TradeParty
from apps.einvoicing.domain.legal import vat_treatment
from apps.einvoicing.models import EInvoiceRecord
from apps.einvoicing.services.issuance import FacturX, build_facturx, register_issued
from apps.einvoicing.services.lifecycle import verify_chain
from apps.einvoicing.services.transmission import InvalidWebhookSignature, receive_webhook, submit_to_pdp
from apps.einvoicing.settings import pdp_provider


@dataclass(frozen=True, slots=True)
class LifecycleEventView:
    state: str
    state_label: str
    source: str
    at: datetime


@dataclass(frozen=True, slots=True)
class EInvoiceView:
    number: str
    profile: str
    state: str
    state_label: str
    provider: str
    external_id: str
    chain_intact: bool
    events: tuple[LifecycleEventView, ...]


def einvoice(invoice_id: UUID) -> EInvoiceView | None:
    """Facture électronique d'une facture émise, avec son journal, ou None."""
    record = EInvoiceRecord.objects.filter(invoice_id=invoice_id).first()
    if record is None:
        return None
    labels = dict(LifecycleState.choices)
    return EInvoiceView(
        number=record.number,
        profile=record.profile,
        state=record.lifecycle_state,
        state_label=labels.get(record.lifecycle_state, record.lifecycle_state),
        provider=record.provider,
        external_id=record.external_id,
        chain_intact=verify_chain(invoice_id)[0],
        events=tuple(
            LifecycleEventView(
                state=e.state, state_label=labels.get(e.state, e.state), source=e.source, at=e.occurred_at
            )
            for e in record.events.order_by("occurred_at", "id")
        ),
    )


def transmission_enabled() -> bool:
    """Une plateforme agréée est configurée (EINVOICING_PDP_PROVIDER)."""
    return bool(pdp_provider())


def receive_pdp_webhook(provider: str, body: bytes, signature: str) -> int:
    """Notification d'une plateforme. Lève `InvalidWebhookSignature` ou `IntegrationNotConfigured`."""
    return receive_webhook(provider, body, signature)


__all__ = [
    "FACTURX_FILENAME",
    "ConformityReport",
    "EInvoice",
    "EInvoiceError",
    "EInvoiceLine",
    "EInvoiceView",
    "FacturX",
    "InvalidWebhookSignature",
    "InvoiceTypeCode",
    "LifecycleEventView",
    "PostalAddress",
    "TradeParty",
    "build_cii_xml",
    "build_facturx",
    "check_invoice",
    "einvoice",
    "extract_facturx_xml",
    "receive_pdp_webhook",
    "register_issued",
    "submit_to_pdp",
    "transmission_enabled",
    "vat_treatment",
    "verify_chain",
]
