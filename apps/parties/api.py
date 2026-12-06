"""Façade publique du module `parties`."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from apps.parties.domain.phone import normalize_phone
from apps.parties.models import Address, Consent, IdentityRecord, Party
from apps.parties.services.customers import DOCUMENT_TYPES as IDENTITY_DOCUMENT_TYPES
from apps.parties.services.customers import (
    duplicates_of,
    merge_parties,
    record_consent,
    record_identity,
    remove_address,
    save_address,
    save_customer,
)
from apps.parties.services.match_or_create_party import match_or_create_party as _match
from apps.parties.services.organizations import create_organization as _create_org
from apps.parties.services.organizations import update_organization as _update_org
from apps.parties.services.self_service import (
    attach_web_account,
    party_id_for_user,
    personal_data,
    remove_my_address,
    save_my_address,
    set_my_consent,
    update_my_profile,
)


@dataclass(frozen=True, slots=True)
class PartyRef:
    id: UUID
    display_name: str
    email: str
    phone: str
    kind: str = "PERSON"
    siret: str = ""


def _ref(p: Party) -> PartyRef:
    return PartyRef(
        id=p.pk, display_name=p.display_name, email=p.email, phone=p.phone, kind=p.kind, siret=p.siret or ""
    )


def match_or_create_party(
    *, first_name: str, last_name: str, email: str, phone: str
) -> tuple[PartyRef, bool]:
    party, created = _match(first_name=first_name, last_name=last_name, email=email, phone=phone)
    return _ref(party), created


def create_organization(
    *, company_name: str, siret: str = "", email: str = "", phone: str = ""
) -> tuple[PartyRef, bool]:
    """Société (fournisseur). Sans permission propre : à appeler dans un cas d'usage."""
    party, created = _create_org(company_name=company_name, siret=siret, email=email, phone=phone)
    return _ref(party), created


def update_organization(
    party_id: UUID, *, company_name: str, siret: str = "", email: str = "", phone: str = ""
) -> PartyRef:
    """Identité d'une société. Sans permission propre : à appeler dans un cas d'usage."""
    return _ref(_update_org(party_id, company_name=company_name, siret=siret, email=email, phone=phone))


def get_party(party_id: UUID) -> PartyRef:
    return _ref(Party.objects.get(pk=party_id))


def search_party_ids(query: str, *, limit: int = 500) -> list[UUID]:
    """Tiers dont le nom, la raison sociale, l'e-mail, le téléphone ou le SIRET contient `query` (BO-03)."""
    from django.db.models import Q

    query = query.strip()
    if not query:
        return []
    cond = (
        Q(first_name__icontains=query) | Q(last_name__icontains=query) | Q(company_name__icontains=query)
        | Q(email__icontains=query) | Q(siret=query)
    )  # fmt: skip
    try:
        phone = normalize_phone(query) if any(c.isdigit() for c in query) else ""
    except ValueError:
        phone = ""
    if phone:
        cond |= Q(phone=phone)
    return list(Party.objects.filter(cond).values_list("id", flat=True)[:limit])


@dataclass(frozen=True, slots=True)
class AddressView:
    id: UUID
    label: str
    line1: str
    line2: str
    postal_code: str
    city: str
    country: str
    is_default_billing: bool
    is_default_delivery: bool

    @property
    def lines(self) -> tuple[str, ...]:
        return tuple(
            p for p in (self.line1, self.line2, f"{self.postal_code} {self.city}".strip(), self.country) if p
        )


@dataclass(frozen=True, slots=True)
class ConsentView:
    channel_label: str
    granted: bool
    text: str
    source: str
    at: datetime


@dataclass(frozen=True, slots=True)
class CustomerView:
    id: UUID
    version: int
    kind: str
    kind_label: str
    display_name: str
    first_name: str
    last_name: str
    company_name: str
    siret: str
    vat_number: str
    email: str
    phone: str
    fiscal_residence: str
    fiscal_residence_label: str
    notes: str
    archived: bool
    created_at: datetime

    @property
    def is_professional(self) -> bool:
        return self.kind == "ORGANIZATION"


def _customer(p: Party) -> CustomerView:
    return CustomerView(
        id=p.pk, version=p.version, kind=p.kind, kind_label=p.get_kind_display(), display_name=p.display_name,
        first_name=p.first_name, last_name=p.last_name, company_name=p.company_name, siret=p.siret or "",
        vat_number=p.vat_number, email=p.email, phone=p.phone, fiscal_residence=p.fiscal_residence,
        fiscal_residence_label=p.get_fiscal_residence_display(), notes=p.notes, archived=bool(p.archived_at),
        created_at=p.created_at,
    )  # fmt: skip


def _address(a: Address) -> AddressView:
    return AddressView(
        id=a.pk, label=a.label, line1=a.line1, line2=a.line2, postal_code=a.postal_code, city=a.city,
        country=a.country, is_default_billing=a.is_default_billing, is_default_delivery=a.is_default_delivery,
    )  # fmt: skip


def customers(
    *, query: str = "", kind: str = "", include_archived: bool = False, limit: int = 1000
) -> list[CustomerView]:
    qs = Party.objects.order_by("company_name", "last_name", "first_name")
    if not include_archived:
        qs = qs.filter(archived_at__isnull=True)
    if kind in Party.Kind.values:
        qs = qs.filter(kind=kind)
    if query.strip():
        qs = qs.filter(pk__in=search_party_ids(query, limit=limit))
    return [_customer(p) for p in qs[:limit]]


def customer(party_id: UUID) -> CustomerView:
    return _customer(Party.objects.get(pk=party_id))


def customers_by_ids(ids) -> dict[UUID, CustomerView]:
    return {p.pk: _customer(p) for p in Party.objects.filter(pk__in=list(ids))}


def addresses(party_id: UUID) -> list[AddressView]:
    return [_address(a) for a in Address.objects.filter(party_id=party_id)]


def default_address(party_id: UUID, *, purpose: str = "billing") -> AddressView | None:
    flag = "is_default_billing" if purpose == "billing" else "is_default_delivery"
    a = Address.objects.filter(party_id=party_id, **{flag: True}).first()
    return _address(a) if a else None


def snapshot(party_id: UUID, *, purpose: str = "billing") -> dict:
    """Coordonnées figées sur un document (commande, facture)."""
    p = Party.objects.get(pk=party_id)
    a = default_address(party_id, purpose=purpose)
    return {
        "party_id": str(p.pk),
        "kind": p.kind,
        "name": p.display_name,
        "company_name": p.company_name,
        "siret": p.siret or "",
        "vat_number": p.vat_number,
        "email": p.email,
        "phone": p.phone,
        "address": list(a.lines) if a else [],
        "fiscal_residence": p.fiscal_residence,
    }


def duplicates(party_id: UUID) -> list[CustomerView]:
    return [_customer(p) for p in duplicates_of(Party.objects.get(pk=party_id))]


def consents(party_id: UUID) -> list[ConsentView]:
    return [
        ConsentView(
            channel_label=c.get_channel_display(),
            granted=c.granted,
            text=c.text,
            source=c.source,
            at=c.created_at,
        )
        for c in Consent.objects.filter(party_id=party_id)
    ]


def current_consent(party_id: UUID, channel: str) -> bool:
    last = Consent.objects.filter(party_id=party_id, channel=channel).order_by("-created_at").first()
    return bool(last and last.granted)


def identity_documents(party_id: UUID) -> list[tuple[str, datetime]]:
    """Justificatifs présentés : type et date (le contenu chiffré n'est pas exposé ici)."""
    return [
        (IDENTITY_DOCUMENT_TYPES.get(r.document_type, r.document_type), r.created_at)
        for r in IdentityRecord.objects.filter(party_id=party_id)
    ]


def has_identity_record(party_id: UUID) -> bool:
    return IdentityRecord.objects.filter(party_id=party_id).exists()


def fiscal_residence(party_id: UUID) -> str:
    return Party.objects.values_list("fiscal_residence", flat=True).get(pk=party_id)


__all__ = [
    "attach_web_account",
    "party_id_for_user",
    "personal_data",
    "remove_my_address",
    "save_my_address",
    "set_my_consent",
    "update_my_profile",
    "IDENTITY_DOCUMENT_TYPES",
    "AddressView",
    "ConsentView",
    "CustomerView",
    "PartyRef",
    "addresses",
    "consents",
    "current_consent",
    "customer",
    "customers",
    "customers_by_ids",
    "default_address",
    "duplicates",
    "fiscal_residence",
    "has_identity_record",
    "identity_documents",
    "merge_parties",
    "record_consent",
    "record_identity",
    "remove_address",
    "save_address",
    "save_customer",
    "snapshot",
    "update_organization",
    "create_organization",
    "get_party",
    "match_or_create_party",
    "normalize_phone",
    "search_party_ids",
]
