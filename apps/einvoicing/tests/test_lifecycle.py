"""Journal chaîné en ajout seul (repris de test_lifecycle du studio)."""

import pytest
from django.db import IntegrityError, connection, transaction

from apps.core.files import CleanFile, store_file
from apps.einvoicing.domain.codelists import LifecycleState
from apps.einvoicing.models import GENESIS_HASH, EInvoiceRecord, LifecycleEvent
from apps.einvoicing.services.lifecycle import record_event, verify_chain

pytestmark = pytest.mark.django_db


def make_record(number="FAC-2026-00001") -> EInvoiceRecord:
    import hashlib
    import uuid

    content = b"%PDF-1.7 test"
    stored = store_file(
        CleanFile(content=content, mime_type="application/pdf", sha256=hashlib.sha256(content).hexdigest()),
        bucket="private",
        owner_module="billing",
        original_name=f"{number}.pdf",
        prefix="invoices",
    )
    return EInvoiceRecord.objects.create(
        invoice_id=uuid.uuid4(),
        number=number,
        type_code="380",
        profile="EN16931",
        file=stored,
        xml_sha256="0" * 64,
    )


def test_first_event_chains_on_genesis_and_next_on_previous():
    record = make_record()
    first = record_event(record, state=LifecycleState.ISSUED, source="billing.issue")
    second = record_event(record, state=LifecycleState.SUBMITTED, payload={"external_id": "x"})
    assert first.previous_hash == GENESIS_HASH
    assert second.previous_hash == first.event_hash
    assert verify_chain(record.invoice_id) == (True, None)
    record.refresh_from_db()
    assert record.lifecycle_state == LifecycleState.SUBMITTED


def test_failed_attempt_is_logged_without_changing_state():
    record = make_record()
    record_event(record, state=LifecycleState.ISSUED)
    record_event(record, state=LifecycleState.FAILED, payload={"error": "PDPTransportError"})
    record.refresh_from_db()
    assert record.lifecycle_state == LifecycleState.ISSUED
    assert record.events.count() == 2


def test_model_refuses_update_and_delete():
    record = make_record()
    event = record_event(record, state=LifecycleState.ISSUED)
    event.source = "falsifié"
    with pytest.raises(PermissionError):
        event.save()
    with pytest.raises(PermissionError):
        event.delete()


def test_database_refuses_update_and_delete():
    record = make_record()
    event = record_event(record, state=LifecycleState.ISSUED)
    with pytest.raises(IntegrityError), transaction.atomic():
        LifecycleEvent.objects.filter(pk=event.pk).update(source="falsifié")
    with pytest.raises(IntegrityError), transaction.atomic():
        LifecycleEvent.objects.filter(pk=event.pk).delete()


def test_tampering_breaks_chain():
    record = make_record()
    record_event(record, state=LifecycleState.ISSUED)
    tampered = record_event(record, state=LifecycleState.SUBMITTED, payload={"external_id": "x"})
    record_event(record, state=LifecycleState.APPROVED)
    with connection.cursor() as cursor:  # contourne le déclencheur, comme le ferait un accès direct
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
        cursor.execute(
            "ALTER TABLE einvoicing_lifecycleevent DISABLE TRIGGER einvoicing_lifecycleevent_append_only"
        )
        cursor.execute(
            "UPDATE einvoicing_lifecycleevent SET payload = %s WHERE id = %s",
            ['{"external_id": "y"}', tampered.pk],
        )
        cursor.execute(
            "ALTER TABLE einvoicing_lifecycleevent ENABLE TRIGGER einvoicing_lifecycleevent_append_only"
        )
    assert verify_chain(record.invoice_id) == (False, tampered.pk)


def test_unknown_state_is_refused():
    with pytest.raises(ValueError):
        record_event(make_record(), state="INVENTÉ")
