import pytest
from django.db import IntegrityError, transaction

from apps.catalog.tests.fixtures import reference
from apps.core.errors import BusinessRuleViolation
from apps.parts import api as parts
from apps.parts.models import Fitment
from conftest import make_staff

pytestmark = pytest.mark.django_db


@pytest.fixture
def boss(ctx_for):
    return ctx_for(make_staff("boss@example.test", "DIRECTION"))


def test_reference_normalization():
    assert parts.normalize_reference("7701-208 265") == "7701208265"
    assert parts.normalize_reference("à-b.c") == "ABC"


def test_unique_used_part_is_serial(boss):
    ref = reference(boss)
    p = parts.create_part(
        boss,
        title="Moteur d'occasion",
        category_id=ref["pleaf"].pk,
        data={"condition": "USED"},
        unique_item=True,
    )
    assert p.tracking == "SERIAL"


def test_confirmed_fitment_needs_source_and_is_traced(boss):
    ref = reference(boss)
    p = parts.create_part(boss, title="Plaquettes", category_id=ref["pleaf"].pk, data={"condition": "NEW"})
    with pytest.raises(BusinessRuleViolation):
        parts.save_fitment(boss, part_id=p.pk, configuration_id=ref["conf"].pk, status="CONFIRMED")
    f = parts.save_fitment(
        boss, part_id=p.pk, configuration_id=ref["conf"].pk, status="CONFIRMED", source="Catalogue Bosch 2026"
    )
    assert f.verified_by_id == boss.actor.pk and f.verified_at is not None
    with pytest.raises(IntegrityError), transaction.atomic():
        Fitment.objects.filter(pk=f.pk).update(source="")


def test_compatibility_filter_and_status(boss):
    ref = reference(boss)
    p = parts.create_part(boss, title="Plaquettes", category_id=ref["pleaf"].pk, data={"condition": "NEW"})
    parts.save_fitment(boss, part_id=p.pk, configuration_id=ref["conf"].pk, status="UNVERIFIED")
    assert parts.fitment_status_for([p.product_id], ref["conf"].pk) == {p.product_id: "UNVERIFIED"}
