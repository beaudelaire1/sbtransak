"""Fiche client complète (SPEC §5.2) : identité, adresses, consentements, justificatif, doublons, fusion."""

from __future__ import annotations

import re
from uuid import UUID

from django.db import IntegrityError, transaction
from django.db.models import Q

from apps.core import crypto, time
from apps.core.errors import BusinessRuleViolation
from apps.core.models.base import uuid7
from apps.core.usecase import UseCaseContext, use_case
from apps.parties.domain.phone import normalize_phone
from apps.parties.models import Address, Consent, IdentityRecord, Party

IDENTITY_CONTEXT = "parties.identity"  # suivi de « :<id du justificatif> » (chiffré lié à sa fiche)
DOCUMENT_TYPES = {
    "ID_CARD": "Carte nationale d'identité",
    "PASSPORT": "Passeport",
    "RESIDENCE_PERMIT": "Titre de séjour",
    "DRIVING_LICENCE": "Permis de conduire",
}
VAT_RE = re.compile(r"^[A-Z]{2}[0-9A-Z]{2,13}$")


def _clean_identity(
    kind: str,
    first_name: str,
    last_name: str,
    company_name: str,
    siret: str,
    vat_number: str,
    email: str,
    phone: str,
) -> dict:
    if kind not in Party.Kind.values:
        raise BusinessRuleViolation("kind", "Type de client inconnu.", field="kind")
    if kind == Party.Kind.ORGANIZATION and not company_name.strip():
        raise BusinessRuleViolation(
            "company_name", "Un client professionnel porte une raison sociale.", field="company_name"
        )
    if kind == Party.Kind.PERSON and not (last_name.strip() or company_name.strip()):
        raise BusinessRuleViolation("last_name", "Indiquez le nom du client.", field="last_name")
    siret_value = re.sub(r"\s", "", siret or "")
    if siret_value and not re.fullmatch(r"[0-9]{14}", siret_value):
        raise BusinessRuleViolation("siret", "Le SIRET compte 14 chiffres.", field="siret")
    vat = re.sub(r"\s", "", vat_number or "").upper()
    if vat and not VAT_RE.fullmatch(vat):
        raise BusinessRuleViolation(
            "vat_number", "Numéro de TVA intracommunautaire invalide.", field="vat_number"
        )
    try:
        phone_value = normalize_phone(phone)
    except ValueError as exc:
        raise BusinessRuleViolation("phone", "Téléphone invalide.", field="phone") from exc
    return {
        "kind": kind,
        "first_name": first_name.strip()[:100],
        "last_name": last_name.strip()[:100],
        "company_name": company_name.strip()[:160],
        "siret": siret_value or None,
        "vat_number": vat,
        "email": (email or "").strip().lower(),
        "phone": phone_value,
    }


@use_case(permission="parties.manage_customers", audit="parties.customer.save")
def save_customer(
    ctx: UseCaseContext,
    *,
    party_id: UUID | None = None,
    expected_version: int | None = None,
    kind: str = "PERSON",
    first_name: str = "",
    last_name: str = "",
    company_name: str = "",
    siret: str = "",
    vat_number: str = "",
    email: str = "",
    phone: str = "",
    fiscal_residence: str = "FR",
    notes: str = "",
) -> Party:
    """Création ou modification (PTY-01, PTY-03). Les doublons sont signalés, pas bloqués (PTY-05)."""
    values = _clean_identity(kind, first_name, last_name, company_name, siret, vat_number, email, phone)
    if fiscal_residence not in Party.FiscalResidence.values:
        raise BusinessRuleViolation(
            "fiscal_residence", "Résidence fiscale inconnue.", field="fiscal_residence"
        )
    if values["siret"] and Party.objects.filter(siret=values["siret"]).exclude(pk=party_id).exists():
        raise BusinessRuleViolation("siret", "Ce SIRET est déjà celui d'un autre tiers.", field="siret")
    values["notes"] = notes.strip()
    if party_id is None:
        party = Party.objects.create(
            **values, fiscal_residence=fiscal_residence, fiscal_residence_declared_at=time.now()
        )
    else:
        party = Party.objects.select_for_update().get(pk=party_id)
        if party.fiscal_residence != fiscal_residence:
            values["fiscal_residence_declared_at"] = time.now()
        values["fiscal_residence"] = fiscal_residence
        for k, v in values.items():
            setattr(party, k, v)
        party.save_versioned(expected_version=expected_version or 0, update_fields=list(values))
    ctx.audit(party, **{k: str(v) for k, v in values.items() if k != "notes"})
    return party


@use_case(permission="parties.manage_customers", audit="parties.address.save")
def save_address(
    ctx: UseCaseContext,
    *,
    party_id: UUID,
    address_id: UUID | None = None,
    label: str = "",
    line1: str,
    line2: str = "",
    postal_code: str,
    city: str,
    country: str = "France",
    is_default_billing: bool = False,
    is_default_delivery: bool = False,
) -> Address:
    if not (line1.strip() and postal_code.strip() and city.strip()):
        raise BusinessRuleViolation(
            "address", "Adresse, code postal et ville sont obligatoires.", field="line1"
        )
    party = Party.objects.select_for_update().get(pk=party_id)
    first = not party.addresses.exists()
    values = {
        "label": label.strip()[:60],
        "line1": line1.strip()[:200],
        "line2": line2.strip()[:200],
        "postal_code": postal_code.strip()[:10],
        "city": city.strip()[:100],
        "country": (country or "France").strip()[:60],
    }
    billing, delivery = is_default_billing or first, is_default_delivery or first
    if billing:
        party.addresses.filter(is_default_billing=True).exclude(pk=address_id).update(
            is_default_billing=False
        )
    if delivery:
        party.addresses.filter(is_default_delivery=True).exclude(pk=address_id).update(
            is_default_delivery=False
        )
    if address_id is None:
        address = Address.objects.create(
            party=party, **values, is_default_billing=billing, is_default_delivery=delivery
        )
    else:
        address = party.addresses.get(pk=address_id)
        for k, v in values.items():
            setattr(address, k, v)
        address.is_default_billing = billing or address.is_default_billing
        address.is_default_delivery = delivery or address.is_default_delivery
        address.save()
    ctx.audit(party, address=" / ".join(address.as_lines()))
    return address


@use_case(permission="parties.manage_customers", audit="parties.address.remove")
def remove_address(ctx: UseCaseContext, *, party_id: UUID, address_id: UUID) -> None:
    address = Address.objects.get(pk=address_id, party_id=party_id)
    address.delete()
    ctx.audit(("parties.Party", str(party_id)), removed_address=" / ".join(address.as_lines()))


@use_case(permission="parties.manage_customers", audit="parties.consent.record")
def record_consent(
    ctx: UseCaseContext, *, party_id: UUID, channel: str, granted: bool, text: str, source: str
) -> Consent:
    """PTY-06 : date, canal, texte présenté. Un retrait s'enregistre comme un nouveau consentement refusé."""
    if channel not in Consent.Channel.values:
        raise BusinessRuleViolation("channel", "Canal inconnu.", field="channel")
    if not text.strip():
        raise BusinessRuleViolation("text", "Le texte présenté au client est obligatoire.", field="text")
    consent = Consent.objects.create(
        party_id=party_id,
        channel=channel,
        granted=granted,
        text=text.strip(),
        source=source.strip()[:60] or "gestion",
        recorded_by=ctx.actor,
    )
    ctx.audit(("parties.Party", str(party_id)), channel=channel, granted=granted)
    return consent


@use_case(permission="parties.manage_customers", audit="parties.identity.record")
def record_identity(
    ctx: UseCaseContext,
    *,
    party_id: UUID,
    document_type: str,
    document_number: str,
    issued_by: str = "",
    issued_at: str = "",
    birth_date: str = "",
    birth_place: str = "",
) -> IdentityRecord:
    """PTY-07 : justificatif chiffré. Exigé pour un règlement en espèces au-delà du plafond résident."""
    if document_type not in DOCUMENT_TYPES:
        raise BusinessRuleViolation("document_type", "Type de pièce inconnu.", field="document_type")
    if not document_number.strip():
        raise BusinessRuleViolation(
            "document_number", "Numéro de pièce obligatoire.", field="document_number"
        )
    payload = {
        "document_type": document_type,
        "document_number": document_number.strip()[:40],
        "issued_by": issued_by.strip()[:120],
        "issued_at": str(issued_at or ""),
        "birth_date": str(birth_date or ""),
        "birth_place": birth_place.strip()[:120],
    }
    record_id = uuid7()
    record = IdentityRecord.objects.create(
        id=record_id,
        party_id=party_id,
        document_type=document_type,
        payload=crypto.encrypt(payload, context=f"{IDENTITY_CONTEXT}:{record_id}"),
        recorded_by=ctx.actor,
    )
    ctx.audit(("parties.Party", str(party_id)), identity_document=DOCUMENT_TYPES[document_type])
    return record


def duplicates_of(party: Party) -> list[Party]:
    """PTY-05 : même e-mail, même téléphone ou même SIRET."""
    cond = Q()
    if party.email:
        cond |= Q(email__iexact=party.email)
    if party.phone:
        cond |= Q(phone=party.phone)
    if party.siret:
        cond |= Q(siret=party.siret)
    if not cond:
        return []
    return list(
        Party.objects.filter(cond, archived_at__isnull=True).exclude(pk=party.pk).order_by("created_at")
    )


@use_case(permission="parties.merge_parties", audit="parties.merge")
def merge_parties(ctx: UseCaseContext, *, keep_id: UUID, merge_id: UUID) -> Party:
    """PTY-05 : rattache tout ce qui référence le doublon au tiers conservé, puis archive le doublon.

    Les tables en ajout seul (registre, historiques) refusent la modification : la fusion échoue alors
    entièrement, sans effet partiel.
    """
    if keep_id == merge_id:
        raise BusinessRuleViolation("merge_same", "Choisissez deux tiers différents.")
    keep = Party.objects.select_for_update().get(pk=keep_id)
    other = Party.objects.select_for_update().get(pk=merge_id)
    if other.archived_at:
        raise BusinessRuleViolation("merge_archived", "Ce tiers est déjà archivé.")
    moved: dict[str, int] = {}
    for flag in ("is_default_billing", "is_default_delivery"):
        if keep.addresses.filter(**{flag: True}).exists():
            other.addresses.update(**{flag: False})
    try:
        with transaction.atomic():
            for rel in Party._meta.related_objects:
                if rel.one_to_one and rel.related_model.objects.filter(**{rel.field.name: keep}).exists():
                    if rel.related_model.objects.filter(**{rel.field.name: other}).exists():
                        raise BusinessRuleViolation(
                            "merge_conflict",
                            f"Les deux tiers ont chacun un(e) {rel.related_model._meta.verbose_name} : "
                            "fusion impossible.",
                        )
                    continue
                if rel.many_to_many:
                    continue
                count = rel.related_model._base_manager.filter(**{rel.field.name: other}).update(
                    **{rel.field.name: keep}
                )
                if count:
                    moved[rel.related_model._meta.label] = count
    except IntegrityError as exc:
        raise BusinessRuleViolation(
            "merge_blocked",
            "Fusion impossible : ce tiers figure dans un document figé (registre, historique).",
        ) from exc
    for field in ("email", "phone", "vat_number"):
        if not getattr(keep, field) and getattr(other, field):
            setattr(keep, field, getattr(other, field))
    siret = other.siret
    other.siret = None
    other.archived_at = time.now()
    other.notes = (other.notes + f"\nFusionné dans {keep.display_name} ({keep.pk}).").strip()
    other.save(update_fields=["siret", "archived_at", "notes", "updated_at"])
    if not keep.siret and siret:
        keep.siret = siret
    keep.save(update_fields=["email", "phone", "vat_number", "siret", "updated_at"])
    ctx.audit(keep, merged=str(other.pk), moved=moved)
    return keep
