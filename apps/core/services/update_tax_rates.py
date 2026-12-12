from decimal import Decimal

from apps.core.domain.tax_rates import TAX_GATE, validate_tax_parameters
from apps.core.errors import StaleObject
from apps.core.models import DecisionGate
from apps.core.usecase import UseCaseContext, use_case


@use_case(permission="core.manage_settings", audit="decision_gate.tax_rates")
def update_tax_rates(
    ctx: UseCaseContext, *, expected_version: int, standard: Decimal, reduced: Decimal
) -> DecisionGate:
    """Taux de TVA de D-11, modifiables avant comme après la décision (statut du verrou inchangé).

    Seules les lignes chiffrées ensuite prennent le nouveau taux : les lignes de commande et les
    factures gardent le taux figé au moment du chiffrage.
    """
    parameters = validate_tax_parameters({"rates": {"STANDARD": standard, "REDUCED": reduced}})
    gate = DecisionGate.objects.select_for_update().get(code=TAX_GATE)
    if gate.version != expected_version:
        raise StaleObject()
    before = gate.parameters
    if before == parameters:
        return gate
    gate.parameters = parameters
    gate.save_versioned(expected_version=expected_version, update_fields=["parameters"])
    ctx.audit(gate, before=before, after=parameters)
    return gate
