from decimal import Decimal

import pytest

from apps.catalog import api as catalog
from apps.catalog.tests.fixtures import ready_vehicle, reference
from apps.core.errors import BusinessRuleViolation
from apps.inventory import api as inventory
from apps.vehicles import api as vehicles
from apps.vehicles.domain.states import DisplayStatus, display_status
from apps.vehicles.domain.vin import mask_plate, normalize_vin
from conftest import make_staff

pytestmark = pytest.mark.django_db


@pytest.fixture
def boss(ctx_for):
    return ctx_for(make_staff("boss@example.test", "DIRECTION"))


def test_vin_normalization_and_plate_mask():
    assert normalize_vin(" jtfde626-000123456 ") == "JTFDE626000123456"
    with pytest.raises(ValueError):
        normalize_vin("JTFDE6260001234IO")
    assert mask_plate("GF-123-AB") == "GF-•••-AB"


def test_used_vehicle_requires_vin_and_unique_vin(boss):
    ref = reference(boss)
    with pytest.raises(BusinessRuleViolation):
        vehicles.create_vehicle(
            boss, title="x", category_id=None, data={"model_id": ref["model"].pk, "condition": "USED"}
        )
    ready_vehicle(boss, ref)
    with pytest.raises(BusinessRuleViolation):
        ready_vehicle(boss, ref)  # même VIN


def test_lifecycle_guards_and_withdraw_unpublishes(boss):
    ref = reference(boss)
    v = vehicles.create_vehicle(
        boss,
        title="Hilux",
        category_id=ref["vleaf"].pk,
        data={"model_id": ref["model"].pk, "condition": "NEW"},
    )
    with pytest.raises(BusinessRuleViolation) as exc:
        vehicles.mark_ready(boss, vehicle_id=v.pk)
    assert "prix d'achat" in exc.value.message
    ready = ready_vehicle(boss, ref)
    catalog.publish_product(boss, product_id=ready.product_id)
    vehicles.withdraw(boss, vehicle_id=ready.pk, reason="Accident constaté")
    assert catalog.get_product(ready.product_id).status == "UNPUBLISHED"


def test_reserved_vehicle_cannot_go_back_to_preparation(boss):
    ref = reference(boss)
    v = ready_vehicle(boss, ref)
    inventory.adjust_stock(
        boss,
        product_id=v.product_id,
        tracking="SERIAL",
        delta=1,
        reason="INITIAL",
        comment="Stock initial",
        unit_cost=Decimal("21000"),
    )
    inventory.allocate(boss, product_id=v.product_id, quantity=1, holder="test:1", expires_at=None)
    with pytest.raises(BusinessRuleViolation):
        vehicles.back_to_preparation(boss, vehicle_id=v.pk, reason="Révision")


def test_display_status_is_derived():
    assert display_status("READY", on_hand=1, allocated=0, sold=False) == DisplayStatus.AVAILABLE
    assert display_status("READY", on_hand=1, allocated=1, sold=False) == DisplayStatus.RESERVED
    assert display_status("READY", on_hand=0, allocated=0, sold=True) == DisplayStatus.SOLD
    assert display_status("WITHDRAWN", on_hand=1, allocated=0, sold=False) == DisplayStatus.HIDDEN


def test_costs_are_hidden_without_permission(boss):
    ref = reference(boss)
    v = ready_vehicle(boss, ref)
    assert vehicles.staff_view(v.pk, with_costs=True).cost_price == Decimal("21000")
    assert vehicles.staff_view(v.pk, with_costs=False).cost_price is None
