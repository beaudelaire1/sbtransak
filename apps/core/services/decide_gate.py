from typing import Any

from apps.core import time
from apps.core.domain.gates import GateStatus
from apps.core.domain.tax_rates import TAX_GATE, validate_tax_parameters
from apps.core.errors import BusinessRuleViolation, StaleObject
from apps.core.models import DecisionGate
from apps.core.usecase import UseCaseContext, use_case


@use_case(permission="core.decide_gate", audit="decision_gate.decide")
def decide_gate(
    ctx: UseCaseContext,
    *,
    code: str,
    decision: str,
    expected_version: int,
    parameters: dict[str, Any] | None = None,
) -> DecisionGate:
    """Tranche (ou révise) un verrou. Sans `parameters`, les paramètres déjà saisis sont conservés
    (taux de TVA de D-11 réglés avant la décision, par exemple)."""
    decision = decision.strip()
    if not decision:
        raise BusinessRuleViolation("decision_required", "Saisissez la décision retenue.", field="decision")
    gate = DecisionGate.objects.select_for_update().get(code=code)
    if gate.version != expected_version:
        raise StaleObject()
    before = {"status": gate.status, "decision": gate.decision}
    gate.decision = decision
    if parameters is not None:
        gate.parameters = validate_tax_parameters(parameters) if code == TAX_GATE else parameters
    gate.decided_by = ctx.actor
    gate.decided_at = time.now()
    gate.version += 1
    gate.save(update_fields=["decision", "parameters", "decided_by", "decided_at", "version", "updated_at"])
    gate.transition_to(GateStatus.DECIDED, ctx=ctx, reason=decision)
    ctx.audit(gate, before=before, after={"status": gate.status, "decision": decision})
    return gate


@use_case(permission="core.decide_gate", audit="decision_gate.reopen")
def reopen_gate(ctx: UseCaseContext, *, code: str, reason: str) -> DecisionGate:
    gate = DecisionGate.objects.select_for_update().get(code=code)
    gate.transition_to(GateStatus.PENDING, ctx=ctx, reason=reason)
    gate.decision = ""
    gate.decided_by = None
    gate.decided_at = None
    gate.version += 1
    gate.save(update_fields=["decision", "decided_by", "decided_at", "version", "updated_at"])
    ctx.audit(gate, reason=reason)
    return gate
