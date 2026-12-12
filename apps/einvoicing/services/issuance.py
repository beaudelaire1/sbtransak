"""Factur-X à l'émission : XML CII, PDF/A-3 avec XML joint, enregistrement et journal.

Appelé par `billing.issue_invoice` dans sa transaction, AVANT le calcul de l'empreinte SHA-256 :
l'empreinte scellée est celle du fichier Factur-X final. Toute erreur remonte et annule l'émission.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass

from django.db import transaction

from apps.einvoicing.builders.cii import build_cii_xml
from apps.einvoicing.builders.facturx import embed_facturx
from apps.einvoicing.domain.codelists import LifecycleState
from apps.einvoicing.domain.document import EInvoice
from apps.einvoicing.models import EInvoiceRecord
from apps.einvoicing.services.lifecycle import record_event
from apps.einvoicing.settings import facturx_profile, pdp_provider


@dataclass(frozen=True, slots=True)
class FacturX:
    pdf: bytes
    xml: bytes
    sha256: str  # empreinte du PDF Factur-X final
    xml_sha256: str
    profile: str


def build_facturx(pdf_bytes: bytes, document: EInvoice, *, profile: str | None = None) -> FacturX:
    """PDF Factur-X de `document` à partir du PDF/A-3 déjà mis en page."""
    key = (profile or facturx_profile()).upper()
    xml = build_cii_xml(document, profile=key)
    pdf = embed_facturx(
        pdf_bytes,
        xml,
        number=document.number,
        type_code=document.type_code,
        issued_on=document.issue_date,
        document_id=str(document.invoice_id),
        seller_name=document.seller.name,
        profile=key,
    )
    return FacturX(
        pdf=pdf,
        xml=xml,
        sha256=hashlib.sha256(pdf).hexdigest(),
        xml_sha256=hashlib.sha256(xml).hexdigest(),
        profile=key,
    )


def register_issued(document: EInvoice, facturx: FacturX, *, file_id, actor_id=None) -> EInvoiceRecord:
    """Enregistre la facture électronique émise ; transmission programmée si une plateforme est configurée."""
    buyer_siret = "".join(ch for ch in document.buyer.siret if ch.isdigit())[:14]
    record = EInvoiceRecord.objects.create(
        invoice_id=document.invoice_id,
        number=document.number,
        type_code=document.type_code,
        profile=facturx.profile,
        file_id=file_id,
        xml_sha256=facturx.xml_sha256,
        buyer_siret=buyer_siret,
    )
    record_event(
        record,
        state=LifecycleState.ISSUED,
        source="billing.issue",
        payload={"sha256": facturx.sha256, "xml_sha256": facturx.xml_sha256, "profile": facturx.profile},
        actor_id=actor_id,
    )
    if transmission_applies(record):
        from apps.einvoicing.tasks import transmit_invoice

        record_id = str(record.pk)
        transaction.on_commit(lambda: transmit_invoice.enqueue(record_id))
    return record


def transmission_applies(record: EInvoiceRecord) -> bool:
    """Une plateforme est configurée et l'acheteur est une entreprise identifiée (SIRET) : B2B domestique."""
    return bool(pdp_provider()) and len(record.buyer_siret) == 14
