"""Façade publique du module `registry` (SPEC §5.9)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from apps.registry.domain.identity import DOCUMENT_TYPES, SellerIdentity
from apps.registry.models import PaymentMethod, RegisterAccess, RegisterEntry
from apps.registry.services.register import log_access, record_entry, rectify_entry
from apps.registry.services.register import seller_identity as _identity

Source = RegisterEntry.Source
Action = RegisterAccess.Action


@dataclass(frozen=True, slots=True)
class EntryView:
    """Ligne du registre. L'identité déchiffrée n'est fournie que par `entry_detail`, après traçage."""

    id: UUID
    number: int
    recorded_at: datetime
    acquired_at: date
    product_id: UUID
    description: str
    identification: str
    seller_id: UUID
    seller_name: str
    price: Decimal
    payment_method: str
    payment_label: str
    source: str
    source_label: str
    source_reference: str
    rectifies_number: int | None
    rectification_reason: str
    rectified_by: tuple[int, ...]
    recorded_by: str


@dataclass(frozen=True, slots=True)
class AccessView:
    at: datetime
    actor: str
    action_label: str
    entry_number: int | None
    period: str
    reason: str


def _view(e: RegisterEntry) -> EntryView:
    return EntryView(
        id=e.pk,
        number=e.number,
        recorded_at=e.recorded_at,
        acquired_at=e.acquired_at,
        product_id=e.product_id,
        description=e.description,
        identification=e.identification,
        seller_id=e.seller_id,
        seller_name=e.seller_name,
        price=e.price,
        payment_method=e.payment_method,
        payment_label=e.get_payment_method_display(),
        source=e.source,
        source_label=e.get_source_display(),
        source_reference=e.source_reference,
        rectifies_number=e.rectifies.number if e.rectifies_id else None,
        rectification_reason=e.rectification_reason,
        rectified_by=tuple(r.number for r in e.rectifications.all()),
        recorded_by=(e.recorded_by.get_full_name() or e.recorded_by.email) if e.recorded_by_id else "Système",
    )


def _qs():
    return RegisterEntry.objects.select_related("rectifies", "recorded_by").prefetch_related("rectifications")


def entries(
    *, start: date | None = None, end: date | None = None, query: str = "", limit: int = 2000
) -> list[EntryView]:
    """Inscriptions par date d'inscription (heure de Cayenne), du plus ancien au plus récent."""
    from django.db.models import Q

    from apps.core import time

    qs = _qs().order_by("number")
    if start:
        qs = qs.filter(recorded_at__gte=datetime.combine(start, datetime.min.time(), tzinfo=time.BUSINESS_TZ))
    if end:
        qs = qs.filter(recorded_at__lt=datetime.combine(end, datetime.max.time(), tzinfo=time.BUSINESS_TZ))
    if query.strip():
        q = query.strip()
        cond = Q(description__icontains=q) | Q(identification__icontains=q) | Q(seller_name__icontains=q)
        if q.isdigit():
            cond |= Q(number=int(q))
        qs = qs.filter(cond)
    return [_view(e) for e in qs[:limit]]


def entry(entry_id: UUID) -> EntryView:
    return _view(_qs().get(pk=entry_id))


def entry_identity(entry_id: UUID) -> SellerIdentity:
    """Identité déchiffrée. L'appelant a tracé la consultation (`log_access`)."""
    return _identity(RegisterEntry.objects.get(pk=entry_id))


def identities(entry_ids) -> dict[UUID, SellerIdentity]:
    return {e.pk: _identity(e) for e in RegisterEntry.objects.filter(pk__in=list(entry_ids))}


def entries_for_product(product_id: UUID) -> list[EntryView]:
    return [_view(e) for e in _qs().filter(product_id=product_id).order_by("number")]


def access_log(limit: int = 200) -> list[AccessView]:
    out = []
    for a in RegisterAccess.objects.select_related("actor", "entry").order_by("-created_at")[:limit]:
        period = ""
        if a.period_start or a.period_end:
            period = (
                f"{a.period_start:%d/%m/%Y} → {a.period_end:%d/%m/%Y}"
                if a.period_start and a.period_end
                else ""
            )
        out.append(
            AccessView(
                at=a.created_at,
                actor=a.actor.get_full_name() or a.actor.email,
                action_label=a.get_action_display(),
                entry_number=a.entry.number if a.entry_id else None,
                period=period,
                reason=a.reason,
            )
        )
    return out


__all__ = [
    "DOCUMENT_TYPES",
    "AccessView",
    "Action",
    "EntryView",
    "PaymentMethod",
    "SellerIdentity",
    "Source",
    "access_log",
    "entries",
    "entries_for_product",
    "entry",
    "entry_identity",
    "identities",
    "log_access",
    "record_entry",
    "rectify_entry",
]
