import pytest
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, InternalError, connection, transaction

from apps.core import api as core
from apps.core.errors import GateNotDecided, InvalidTransition, StaleObject
from apps.core.models import AuditEntry, DecisionGate

pytestmark = pytest.mark.django_db


def test_21_gates_are_seeded_pending():
    gates = core.list_gates()
    assert [g.code for g in gates] == [f"D-{i:02d}" for i in range(1, 22)]
    assert {g.status for g in gates} == {"PENDING"}
    # D-11 et D-12 sont réglées dans les paramètres : elles ne comptent pas parmi les décisions attendues.
    assert core.pending_gate_count() == 19


def test_feature_is_blocked_until_gate_is_decided(ctx_for, direction):
    with pytest.raises(GateNotDecided):
        core.require_gate("D-04")
    gate = core.get_gate("D-04")
    core.decide_gate(
        ctx_for(direction), code="D-04", decision="Paiement par lien sécurisé.", expected_version=gate.version
    )
    assert core.require_gate("D-04") == {}
    decided = DecisionGate.objects.get(code="D-04")
    assert decided.status == "DECIDED" and decided.decided_by == direction
    history = list(decided.status_changes.values_list("from_status", "to_status"))
    assert history == [("PENDING", "DECIDED")]
    assert AuditEntry.objects.filter(action="decision_gate.decide", entity_id=str(decided.pk)).exists()


def test_reopen_then_invalid_transition(ctx_for, direction):
    gate = core.get_gate("D-06")
    core.decide_gate(
        ctx_for(direction),
        code="D-06",
        decision="Retrait et livraison locale.",
        expected_version=gate.version,
    )
    core.reopen_gate(ctx_for(direction), code="D-06", reason="À revoir avec le client")
    assert core.get_gate("D-06").status == "PENDING"
    with pytest.raises(InvalidTransition):
        core.reopen_gate(ctx_for(direction), code="D-06", reason="encore")


def test_commercial_cannot_decide(ctx_for, commercial):
    with pytest.raises(PermissionDenied):
        core.decide_gate(ctx_for(commercial), code="D-01", decision="x", expected_version=1)


def test_stale_version_is_rejected(ctx_for, direction):
    with pytest.raises(StaleObject):
        core.decide_gate(ctx_for(direction), code="D-01", decision="x", expected_version=99)


def test_business_settings_optimistic_lock(ctx_for, direction):
    version, _ = core.business_settings_values()
    core.update_business_settings(ctx_for(direction), expected_version=version, values={"city": "Cayenne"})
    assert core.business_info().address == "Cayenne"
    with pytest.raises(StaleObject):
        core.update_business_settings(ctx_for(direction), expected_version=version, values={"city": "Kourou"})


def test_audit_is_append_only(ctx_for, direction):
    gate = core.get_gate("D-02")
    core.decide_gate(ctx_for(direction), code="D-02", decision="48 h", expected_version=gate.version)
    entry = AuditEntry.objects.first()
    with pytest.raises((IntegrityError, InternalError)), transaction.atomic():
        AuditEntry.objects.filter(pk=entry.pk).update(action="falsifié")
    with pytest.raises((IntegrityError, InternalError)), transaction.atomic():
        AuditEntry.objects.filter(pk=entry.pk).delete()


def test_postgres_extensions_and_search_config():
    with connection.cursor() as cursor:
        cursor.execute("SELECT extname FROM pg_extension")
        names = {row[0] for row in cursor.fetchall()}
        cursor.execute("SELECT to_tsvector('french_unaccent', 'Pièces détachées')::text")
        vector = cursor.fetchone()[0]
    assert {"pg_trgm", "unaccent"} <= names
    assert "piec" in vector and "detach" in vector
