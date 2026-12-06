"""Cas d'usage transactionnel (ARCHITECTURE.md §5.1, M1).

Toute écriture métier passe par une fonction décorée par `@use_case`. Le décorateur :
1. ouvre `transaction.atomic()` ;
2. vérifie la permission déclarée, côté serveur ;
3. fournit un contexte (acteur, request_id, adresse IP) ;
4. écrit les événements émis dans `OutboxEvent`, dans la même transaction ;
5. écrit l'entrée d'audit dans la même transaction ;
6. programme la distribution de l'outbox après validation (`on_commit`).
"""

from __future__ import annotations

import functools
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, ParamSpec, TypeVar

from django.core.exceptions import PermissionDenied
from django.db import models, transaction

from apps.core import time
from apps.core.context import current_request_id
from apps.core.events import DomainEvent

if TYPE_CHECKING:
    from django.http import HttpRequest

P = ParamSpec("P")
R = TypeVar("R")

SENSITIVE_KEYS = {"password", "password1", "password2", "document_number", "secret", "token"}


def mask(changes: dict[str, Any]) -> dict[str, Any]:
    return {k: ("***" if k in SENSITIVE_KEYS else v) for k, v in changes.items()}


@dataclass
class UseCaseContext:
    actor: Any = None  # identity.User ou None pour le système
    request_id: str = ""
    ip: str | None = None
    user_agent: str = ""
    events: list[DomainEvent] = field(default_factory=list)
    audit_entity: tuple[str, str] | None = None
    audit_changes: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_request(cls, request: HttpRequest) -> UseCaseContext:
        user = getattr(request, "user", None)
        return cls(
            actor=user if user is not None and user.is_authenticated else None,
            request_id=getattr(request, "request_id", "") or current_request_id(),
            ip=client_ip(request),
            user_agent=request.headers.get("User-Agent", "")[:300],
        )

    @classmethod
    def system(cls) -> UseCaseContext:
        return cls(actor=None, request_id=current_request_id())

    def has_perm(self, perm: str) -> bool:
        if self.actor is None:
            return False
        return bool(self.actor.is_active and self.actor.has_perm(perm))

    def emit(self, event: DomainEvent) -> None:
        self.events.append(event)

    def audit(self, entity: models.Model | tuple[str, str], **changes: Any) -> None:
        if isinstance(entity, models.Model):
            entity = (entity._meta.label, str(entity.pk))
        self.audit_entity = entity
        self.audit_changes.update(changes)


def client_ip(request: HttpRequest) -> str | None:
    """Adresse du client, lue comme le fait allauth (même réglage `TRUSTED_PROXY_COUNT`).

    Derrière N proxys de confiance (Traefik : N = 1), seule la N-ième adresse de X-Forwarded-For en
    partant de la fin a été écrite par un proxy ; les précédentes viennent du navigateur et ne sont
    jamais retenues. Sans proxy déclaré (N = 0), l'adresse de la connexion (REMOTE_ADDR) fait foi.
    """
    import ipaddress

    from django.conf import settings

    trusted = getattr(settings, "TRUSTED_PROXY_COUNT", 0)
    candidate = None
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "")
    if trusted > 0 and forwarded:
        hops = [h.strip() for h in forwarded.split(",")]
        if len(hops) >= trusted:
            candidate = hops[-trusted]
    if not candidate:
        candidate = request.META.get("REMOTE_ADDR", "")
    try:
        return str(ipaddress.ip_address(candidate.strip("[]")))
    except ValueError:
        return None


def _schedule_dispatch() -> None:
    from apps.core.tasks import dispatch_outbox

    dispatch_outbox.enqueue()


def use_case(
    *, permission: str | None = None, audit: str | None = None, public: bool = False
) -> Callable[[Callable[P, R]], Callable[P, R]]:
    """`public=True` : cas d'usage ouvert aux visiteurs (formulaire public), sans permission."""
    if permission is None and not public:
        raise ValueError("Un cas d'usage déclare une permission, ou public=True explicitement.")

    def decorator(fn: Callable[P, R]) -> Callable[P, R]:
        @functools.wraps(fn)
        def wrapper(ctx: UseCaseContext, *args: P.args, **kwargs: P.kwargs) -> R:
            from apps.core.models import AuditEntry, OutboxEvent

            with transaction.atomic():
                if permission and not ctx.has_perm(permission):
                    raise PermissionDenied(permission)
                start = len(ctx.events)
                ctx.audit_entity, ctx.audit_changes = None, {}
                result = fn(ctx, *args, **kwargs)
                now = time.now()
                emitted = ctx.events[start:]
                OutboxEvent.objects.bulk_create(
                    OutboxEvent(
                        name=e.name,
                        payload=e.payload(),
                        occurred_at=now,
                        available_at=now,
                        request_id=ctx.request_id,
                    )
                    for e in emitted
                )
                if audit:
                    entity = ctx.audit_entity
                    if entity is None and isinstance(result, models.Model):
                        entity = (result._meta.label, str(result.pk))
                    AuditEntry.objects.create(
                        actor=ctx.actor,
                        action=audit,
                        entity_type=entity[0] if entity else "",
                        entity_id=entity[1] if entity else "",
                        changes=mask(ctx.audit_changes),
                        ip=ctx.ip,
                        user_agent=ctx.user_agent,
                        request_id=ctx.request_id,
                        at=now,
                    )
                if emitted:
                    transaction.on_commit(_schedule_dispatch)
            return result

        wrapper.permission = permission  # type: ignore[attr-defined]
        wrapper.audit_action = audit  # type: ignore[attr-defined]
        return wrapper

    return decorator
