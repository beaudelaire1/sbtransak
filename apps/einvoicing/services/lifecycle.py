"""Journal chaîné du cycle de vie (repris du studio) : ajout seul, empreinte de l'événement précédent."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from apps.core import time
from apps.einvoicing.domain.codelists import LifecycleState
from apps.einvoicing.models import GENESIS_HASH, EInvoiceRecord, LifecycleEvent, compute_event_hash

# États qui ne décrivent pas la transmission : ils n'écrasent pas l'état courant de la facture.
INFORMATIVE = {LifecycleState.FAILED}


def record_event(
    record: EInvoiceRecord,
    *,
    state: str,
    source: str = "system",
    payload: dict | None = None,
    actor_id=None,
    occurred_at: datetime | None = None,
) -> LifecycleEvent:
    """Ajoute un événement au journal de `record`. À appeler dans une transaction."""
    if state not in LifecycleState.values:
        raise ValueError(f"État de cycle de vie inconnu : {state}")
    locked = EInvoiceRecord.objects.select_for_update().get(pk=record.pk)
    last = LifecycleEvent.objects.filter(record=locked).order_by("-occurred_at", "-id").first()
    previous = last.event_hash if last else GENESIS_HASH
    when = occurred_at or time.now()
    if last and when < last.occurred_at:
        when = last.occurred_at  # la chaîne reste ordonnée même si la plateforme date l'événement plus tôt
    payload = payload or {}
    event = LifecycleEvent.objects.create(
        record=locked,
        state=state,
        source=source[:60],
        payload=payload,
        actor_id=actor_id,
        occurred_at=when,
        previous_hash=previous,
        event_hash=compute_event_hash(
            invoice_id=str(locked.invoice_id),
            state=state,
            occurred_at=when,
            payload=payload,
            previous_hash=previous,
        ),
    )
    if state not in INFORMATIVE and locked.lifecycle_state != state:
        locked.lifecycle_state = state
        locked.save(update_fields=["lifecycle_state", "updated_at"])
    record.lifecycle_state = locked.lifecycle_state
    return event


def verify_chain(invoice_id: UUID) -> tuple[bool, UUID | None]:
    """(True, None) si la chaîne de la facture est intacte, sinon (False, premier événement altéré)."""
    previous = GENESIS_HASH
    events = LifecycleEvent.objects.filter(record__invoice_id=invoice_id).order_by("occurred_at", "id")
    for event in events:
        expected = compute_event_hash(
            invoice_id=str(invoice_id),
            state=event.state,
            occurred_at=event.occurred_at,
            payload=event.payload,
            previous_hash=event.previous_hash,
        )
        if event.previous_hash != previous or expected != event.event_hash:
            return False, event.pk
        previous = event.event_hash
    return True, None
