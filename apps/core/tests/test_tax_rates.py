"""Taux de TVA réglables (paramètres de D-11) : schéma, cas d'usage, droits, audit."""

from decimal import Decimal

import pytest
from django.core.exceptions import PermissionDenied

from apps.core import api as core
from apps.core.errors import BusinessRuleViolation, StaleObject
from apps.core.models import AuditEntry, DecisionGate

pytestmark = pytest.mark.django_db


def test_schema_normalizes_and_forces_exempt_to_zero():
    params = core.validate_tax_parameters({"rates": {"STANDARD": "8.5", "REDUCED": 2, "EXEMPT": "20"}})
    assert params == {"rates": {"STANDARD": "8.50", "REDUCED": "2.00", "EXEMPT": "0"}}
    assert core.validate_tax_parameters({}) == {
        "rates": {"STANDARD": "0.00", "REDUCED": "0.00", "EXEMPT": "0"}
    }


@pytest.mark.parametrize(
    "params, code",
    [
        ({"rates": {"STANDARD": "8.5"}, "octroi": "2"}, "tax_parameters_unknown"),
        ({"rates": {"INTERMEDIATE": "10"}}, "tax_parameters_unknown"),
        ({"rates": {"STANDARD": "100.01"}}, "tax_rate_range"),
        ({"rates": {"REDUCED": "-1"}}, "tax_rate_range"),
        ({"rates": {"STANDARD": "8.555"}}, "tax_rate_precision"),
        ({"rates": {"STANDARD": "huit"}}, "tax_rate_invalid"),
        ({"rates": {"STANDARD": "NaN"}}, "tax_rate_invalid"),
        ({"rates": {"STANDARD": True}}, "tax_rate_invalid"),
        ({"rates": ["8.5"]}, "tax_parameters_invalid"),
        (["8.5"], "tax_parameters_invalid"),
    ],
)
def test_schema_rejects(params, code):
    with pytest.raises(BusinessRuleViolation) as exc:
        core.validate_tax_parameters(params)
    assert exc.value.code == code


def test_defaults_are_zero_and_gate_stays_pending():
    tax = core.tax_rates()
    assert (tax.standard, tax.reduced, tax.exempt) == (0, 0, 0)
    assert not tax.gate_decided
    assert core.tax_parameters() == {"rates": {"STANDARD": "0.00", "REDUCED": "0.00", "EXEMPT": "0"}}


def test_update_is_audited_versioned_and_kept_when_gate_is_decided(ctx_for, direction):
    tax = core.tax_rates()
    core.update_tax_rates(
        ctx_for(direction), expected_version=tax.version, standard=Decimal("8.5"), reduced=Decimal("2.1")
    )
    gate = DecisionGate.objects.get(code="D-11")
    assert gate.status == "PENDING"
    assert gate.parameters == {"rates": {"STANDARD": "8.50", "REDUCED": "2.10", "EXEMPT": "0"}}
    entry = AuditEntry.objects.get(action="decision_gate.tax_rates")
    assert entry.entity_id == str(gate.pk)
    with pytest.raises(StaleObject):
        core.update_tax_rates(
            ctx_for(direction), expected_version=tax.version, standard=Decimal("5"), reduced=Decimal("0")
        )

    # Trancher (ou réviser) D-11 sans paramètres conserve les taux, qui restent modifiables ensuite.
    core.decide_gate(
        ctx_for(direction), code="D-11", decision="TVA réglée par la direction", expected_version=gate.version
    )
    assert core.tax_rates().standard == Decimal("8.50") and core.tax_rates().gate_decided
    core.update_tax_rates(
        ctx_for(direction),
        expected_version=core.tax_rates().version,
        standard=Decimal("20"),
        reduced=Decimal("5.5"),
    )
    assert core.tax_parameters()["rates"] == {"STANDARD": "20.00", "REDUCED": "5.50", "EXEMPT": "0"}


def test_update_rejects_out_of_range_and_unauthorized(ctx_for, direction, commercial):
    version = core.tax_rates().version
    with pytest.raises(BusinessRuleViolation):
        core.update_tax_rates(
            ctx_for(direction), expected_version=version, standard=Decimal("101"), reduced=Decimal("0")
        )
    with pytest.raises(PermissionDenied):
        core.update_tax_rates(
            ctx_for(commercial), expected_version=version, standard=Decimal("8.5"), reduced=Decimal("0")
        )
    assert DecisionGate.objects.get(code="D-11").parameters == {}
    assert not AuditEntry.objects.filter(action="decision_gate.tax_rates").exists()


def test_d11_d12_are_shown_as_settled_by_direction():
    gates = {g.code: g for g in core.list_gates()}
    assert (
        gates["D-11"].settings_driven
        and gates["D-11"].default_behaviour == "TVA réglée dans Paramètres › TVA."
    )
    assert gates["D-12"].status_label == "Réglée par la direction"
    assert core.pending_gate_count() == 19
