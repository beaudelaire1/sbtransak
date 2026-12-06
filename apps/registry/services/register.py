"""Inscriptions au registre (REG-01 à REG-05, BR-60, BR-61)."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from uuid import UUID

from cryptography.exceptions import InvalidTag

from apps.core import crypto, time
from apps.core.errors import BusinessRuleViolation
from apps.core.models.base import uuid7
from apps.core.sequences import next_number
from apps.core.usecase import UseCaseContext, use_case
from apps.registry.domain.identity import SellerIdentity, validate
from apps.registry.models import PaymentMethod, RegisterAccess, RegisterEntry

CRYPTO_CONTEXT = "registry.seller_identity"
# Le chiffré est lié à sa fiche (contexte AAD « …:<id> ») : recopié sur une autre fiche, il ne se
# déchiffre plus. Les fiches antérieures à ce changement (données de développement, avant la mise en
# production) gardent l'ancien contexte ; le registre étant en ajout seul, elles ne sont pas réécrites.
LEGACY_CONTEXT_UNTIL = datetime(2026, 12, 7, tzinfo=UTC)


def _context(entry_id) -> str:
    return f"{CRYPTO_CONTEXT}:{entry_id}"


SEQUENCE = ("register", "continu")  # numéro d'ordre continu, sans remise à zéro annuelle
RETENTION_DAYS = 366


def record_entry(
    ctx: UseCaseContext,
    *,
    product_id: UUID,
    description: str,
    identification: str,
    seller_id: UUID,
    identity: SellerIdentity,
    price: Decimal,
    payment_method: str,
    source: str,
    source_reference: str = "",
    acquired_at: date | None = None,
    rectifies: RegisterEntry | None = None,
    rectification_reason: str = "",
) -> RegisterEntry:
    """Inscrit un bien d'occasion. Appelé dans la transaction de l'entrée en stock (REG-01) : la
    permission est celle du cas d'usage appelant (réception, achat direct, retour client)."""
    validate(identity)
    if payment_method not in PaymentMethod.values:
        raise BusinessRuleViolation("payment_method", "Mode de règlement inconnu.", field="payment_method")
    if price < 0:
        raise BusinessRuleViolation("price", "Prix invalide.", field="price")
    if not identification.strip():
        raise BusinessRuleViolation(
            "identification", "Registre : identification du bien obligatoire (VIN, n° de série ou référence)."
        )
    now = time.now()
    entry_id = uuid7()
    entry = RegisterEntry.objects.create(
        id=entry_id,
        number=next_number(*SEQUENCE),
        recorded_at=now,
        acquired_at=acquired_at or time.business_date(now),
        product_id=product_id,
        description=description.strip()[:300],
        identification=identification.strip()[:120],
        seller_id=seller_id,
        seller_name=identity.name.strip()[:200],
        seller_identity=crypto.encrypt(identity.as_dict(), context=_context(entry_id)),
        price=price,
        payment_method=payment_method,
        source=source,
        source_reference=source_reference[:60],
        rectifies=rectifies,
        rectification_reason=rectification_reason.strip()[:300],
        recorded_by=ctx.actor,
    )
    return entry


@use_case(permission="registry.record_entry", audit="registry.entry.rectify")
def rectify_entry(
    ctx: UseCaseContext,
    *,
    entry_id: UUID,
    reason: str,
    description: str,
    identification: str,
    price: Decimal,
    payment_method: str,
    identity: SellerIdentity | None = None,
) -> RegisterEntry:
    """REG-03 : une erreur se corrige par une inscription rectificative liée, jamais par modification."""
    original = RegisterEntry.objects.get(pk=entry_id)
    if not reason.strip():
        raise BusinessRuleViolation("reason", "Indiquez le motif de la rectification.", field="reason")
    entry = record_entry(
        ctx,
        product_id=original.product_id,
        description=description,
        identification=identification,
        seller_id=original.seller_id,
        identity=identity or seller_identity(original),
        price=price,
        payment_method=payment_method,
        source=RegisterEntry.Source.RECTIFICATION,
        source_reference=f"n° {original.number}",
        acquired_at=original.acquired_at,
        rectifies=original,
        rectification_reason=reason,
    )
    ctx.audit(entry, rectifies=original.number, reason=reason.strip())
    return entry


def seller_identity(entry: RegisterEntry) -> SellerIdentity:
    legacy = entry.recorded_at < LEGACY_CONTEXT_UNTIL
    context = CRYPTO_CONTEXT if legacy else _context(entry.pk)
    try:
        return SellerIdentity(**crypto.decrypt_json(entry.seller_identity, context=context))
    except InvalidTag:
        if not legacy:
            raise
        # Fiche de développement déjà liée à son identifiant.
        return SellerIdentity(**crypto.decrypt_json(entry.seller_identity, context=_context(entry.pk)))


def log_access(
    ctx: UseCaseContext,
    *,
    action: str,
    reason: str,
    entry_id: UUID | None = None,
    period: tuple[date | None, date | None] = (None, None),
    query: str = "",
) -> RegisterAccess:
    """REG-05 : qui, quand, quoi, motif. Hors cas d'usage : une consultation n'écrit rien de métier."""
    if ctx.actor is None or not ctx.has_perm("registry.view_register"):
        from django.core.exceptions import PermissionDenied

        raise PermissionDenied("registry.view_register")
    if not reason.strip():
        raise BusinessRuleViolation("reason", "Indiquez le motif de la consultation.", field="reason")
    return RegisterAccess.objects.create(
        actor=ctx.actor,
        action=action,
        entry_id=entry_id,
        period_start=period[0],
        period_end=period[1],
        query=query[:120],
        reason=reason.strip()[:300],
        ip=ctx.ip,
    )


def purge_access_log() -> int:
    """Conservation d'un an (REG-05)."""
    cutoff = time.now() - timedelta(days=RETENTION_DAYS)
    deleted, _ = RegisterAccess.objects.filter(created_at__lt=cutoff).delete()
    return deleted
