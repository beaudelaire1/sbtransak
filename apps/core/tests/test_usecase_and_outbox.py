from dataclasses import dataclass
from datetime import timedelta
from typing import ClassVar
from uuid import UUID

import pytest
from django.core.exceptions import PermissionDenied

from apps.core import events, time
from apps.core.events import DomainEvent, dispatch_pending, subscribe
from apps.core.models import AuditEntry, OutboxEvent, ProcessedEvent
from apps.core.usecase import use_case

pytestmark = pytest.mark.django_db

calls: list[str] = []


@dataclass(frozen=True, slots=True)
class Pinged(DomainEvent):
    name: ClassVar[str] = "tests.pinged.v1"
    ref: UUID


@dataclass(frozen=True, slots=True)
class Broken(DomainEvent):
    name: ClassVar[str] = "tests.broken.v1"
    ref: UUID


@subscribe("tests.pinged.v1")
def on_ping(payload, event_id):
    calls.append(payload["ref"])


@subscribe("tests.broken.v1")
def on_broken(payload, event_id):
    raise RuntimeError("panne simulée")


@use_case(permission="core.decide_gate", audit="tests.ping")
def ping(ctx, *, ref: UUID, fail: bool = False):
    ctx.audit(("tests.Thing", str(ref)), password="secret", note="ok")
    ctx.emit(Pinged(ref=ref))
    if fail:
        raise ValueError("annulé")
    return ref


@pytest.fixture(autouse=True)
def _reset():
    calls.clear()


def test_use_case_requires_permission(ctx_for, customer):
    with pytest.raises(PermissionDenied):
        ping(ctx_for(customer), ref=UUID(int=1))
    assert not AuditEntry.objects.exists()


def test_use_case_writes_audit_and_outbox_in_same_transaction(
    ctx_for, direction, django_capture_on_commit_callbacks
):
    with django_capture_on_commit_callbacks(execute=True):
        ping(ctx_for(direction), ref=UUID(int=2))
    entry = AuditEntry.objects.get(action="tests.ping")
    assert entry.actor == direction and entry.request_id == "test-request"
    assert entry.changes == {"password": "***", "note": "ok"}  # champs sensibles masqués
    event = OutboxEvent.objects.get(name="tests.pinged.v1")
    assert event.processed_at is not None  # distribué après validation (backend immédiat en test)
    assert calls == [str(UUID(int=2))]


def test_failure_rolls_back_audit_and_events(ctx_for, direction):
    with pytest.raises(ValueError):
        ping(ctx_for(direction), ref=UUID(int=3), fail=True)
    assert not AuditEntry.objects.exists()
    assert not OutboxEvent.objects.exists()


def test_handler_runs_once_even_if_dispatched_twice():
    now = time.now()
    event = OutboxEvent.objects.create(
        name="tests.pinged.v1", payload={"ref": "a"}, occurred_at=now, available_at=now
    )
    dispatch_pending()
    OutboxEvent.objects.filter(pk=event.pk).update(processed_at=None)  # rejeu forcé
    dispatch_pending()
    assert calls == ["a"]
    assert ProcessedEvent.objects.filter(event=event).count() == 1


def test_failing_handler_is_retried_with_backoff_then_quarantined():
    now = time.now()
    event = OutboxEvent.objects.create(
        name="tests.broken.v1", payload={"ref": "b"}, occurred_at=now, available_at=now
    )
    dispatch_pending()
    event.refresh_from_db()
    assert event.attempts == 1 and event.processed_at is None
    assert event.available_at > now + timedelta(seconds=20)
    assert "panne simulée" in event.last_error
    for _ in range(events.MAX_ATTEMPTS - 1):
        OutboxEvent.objects.filter(pk=event.pk).update(available_at=time.now())
        dispatch_pending()
    event.refresh_from_db()
    assert event.attempts == events.MAX_ATTEMPTS
    assert event.quarantined_at is not None


def test_event_names_must_be_versioned():
    with pytest.raises(ValueError):
        subscribe("tests.sans_version")
