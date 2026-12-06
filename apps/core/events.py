"""Événements de domaine et outbox transactionnelle (ARCHITECTURE.md §5.3, ADR-005).

- Un événement est une dataclass immuable avec un nom versionné (`crm.inquiry_received.v1`).
- `ctx.emit(event)` l'écrit dans `OutboxEvent`, dans la transaction du cas d'usage.
- Les gestionnaires s'abonnent par nom (`@subscribe("…")`) dans `handlers.py` :
  ils n'importent jamais le code du module émetteur.
- Le distributeur verrouille les événements dus (`SKIP LOCKED`), appelle chaque
  gestionnaire une seule fois (`ProcessedEvent`) et reprend avec délai croissant.
  Quarantaine après 8 essais.
"""

from __future__ import annotations

import dataclasses
import importlib
import logging
import traceback
from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta
from typing import Any, ClassVar
from uuid import UUID

from django.apps import AppConfig
from django.db import transaction

from apps.core import time

logger = logging.getLogger(__name__)

MAX_ATTEMPTS = 8
QUARANTINE_EVENT = "core.event_quarantined.v1"
BASE_DELAY = timedelta(seconds=30)
MAX_DELAY = timedelta(hours=6)

Handler = Callable[[dict[str, Any], UUID], None]
_registry: dict[str, list[tuple[str, Handler]]] = {}


@dataclass(frozen=True, slots=True)
class DomainEvent:
    name: ClassVar[str]

    def payload(self) -> dict[str, Any]:
        return {k: (str(v) if isinstance(v, UUID) else v) for k, v in dataclasses.asdict(self).items()}


def subscribe(event_name: str) -> Callable[[Handler], Handler]:
    if not event_name.rsplit(".", 1)[-1].startswith("v"):
        raise ValueError(f"Nom d'événement non versionné : {event_name}")

    def decorator(fn: Handler) -> Handler:
        handler_id = f"{fn.__module__}.{fn.__qualname__}"
        handlers = _registry.setdefault(event_name, [])
        if handler_id not in {h for h, _ in handlers}:
            handlers.append((handler_id, fn))
        return fn

    return decorator


def handlers_for(event_name: str) -> list[tuple[str, Handler]]:
    return list(_registry.get(event_name, []))


def autodiscover_handlers(app_config: AppConfig) -> None:
    try:
        importlib.import_module(f"{app_config.name}.handlers")
    except ModuleNotFoundError as exc:
        if exc.name != f"{app_config.name}.handlers":
            raise


def retry_delay(attempts: int) -> timedelta:
    return min(BASE_DELAY * (2 ** max(attempts - 1, 0)), MAX_DELAY)


def dispatch_pending(limit: int = 50) -> int:
    """Distribue les événements dus. Renvoie le nombre d'événements examinés."""
    from apps.core.models import OutboxEvent, ProcessedEvent

    with transaction.atomic():
        events = list(
            OutboxEvent.objects.select_for_update(skip_locked=True)
            .filter(processed_at__isnull=True, quarantined_at__isnull=True, available_at__lte=time.now())
            .order_by("occurred_at")[:limit]
        )
        for event in events:
            done = set(ProcessedEvent.objects.filter(event=event).values_list("handler", flat=True))
            failed: str | None = None
            for handler_id, fn in handlers_for(event.name):
                if handler_id in done:
                    continue
                try:
                    with transaction.atomic():
                        fn(event.payload, event.pk)
                        ProcessedEvent.objects.create(event=event, handler=handler_id)
                except Exception:  # noqa: BLE001 — l'échec d'un gestionnaire ne doit pas bloquer les autres
                    failed = f"{handler_id}\n{traceback.format_exc(limit=5)}"
                    logger.exception("Échec du gestionnaire %s pour %s", handler_id, event.name)
            if failed is None:
                event.processed_at = time.now()
                event.save(update_fields=["processed_at", "updated_at"])
            else:
                event.attempts += 1
                event.last_error = failed[:4000]
                if event.attempts >= MAX_ATTEMPTS:
                    event.quarantined_at = time.now()
                    logger.error("Événement %s mis en quarantaine après %s essais", event.pk, event.attempts)
                    if event.name != QUARANTINE_EVENT:  # pas d'alerte sur l'alerte : aucune boucle
                        OutboxEvent.objects.create(
                            name=QUARANTINE_EVENT,
                            occurred_at=time.now(),
                            available_at=time.now(),
                            payload={
                                "event_id": str(event.pk),
                                "event_name": event.name,
                                "error": event.last_error[:500],
                            },
                        )
                else:
                    event.available_at = time.now() + retry_delay(event.attempts)
                event.save(
                    update_fields=["attempts", "last_error", "quarantined_at", "available_at", "updated_at"]
                )
    return len(events)
