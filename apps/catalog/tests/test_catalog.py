from datetime import timedelta
from decimal import Decimal

import pytest
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction

from apps.catalog import api as catalog
from apps.catalog.domain.pricing import PromotionRule, compute
from apps.catalog.models import Product
from apps.catalog.tests.fixtures import png_bytes, ready_vehicle, reference
from apps.core import time
from apps.core.errors import BusinessRuleViolation
from apps.parts import api as parts
from apps.vehicles import api as vehicles
from conftest import make_staff

pytestmark = pytest.mark.django_db


@pytest.fixture
def boss(ctx_for):
    return ctx_for(make_staff("boss@example.test", "DIRECTION"))


@pytest.fixture
def ref(boss):
    return reference(boss)


def test_compute_takes_best_promotion_without_stacking():
    rules = [
        PromotionRule(1, "−10 %", "PERCENT", Decimal("10")),
        PromotionRule(2, "−500 €", "AMOUNT", Decimal("500")),
    ]
    price = compute(Decimal("4000.00"), rules)
    assert price.discount == Decimal("500") and price.effective_price == Decimal("3500.00")
    assert compute(Decimal("100.00"), [PromotionRule(3, "x", "AMOUNT", Decimal("500"))]).effective_price == 0


def test_sql_and_python_pricing_agree(boss, ref):
    v = ready_vehicle(boss, ref)
    p = parts.create_part(
        boss,
        title="Plaquettes avant",
        category_id=ref["pleaf"].pk,
        list_price=Decimal("59.99"),
        data={"brand_id": ref["brand"].pk, "condition": "NEW"},
        references=[("OEM", "04465-0K240")],
    )
    now = time.now()
    catalog.save_promotion(
        boss,
        name="Freinage −15 %",
        kind="PERCENT",
        value=Decimal("15"),
        starts_at=now - timedelta(days=1),
        ends_at=now + timedelta(days=5),
        is_active=True,
        product_ids=[],
        category_ids=[ref["proot"].pk],
    )
    catalog.save_promotion(
        boss,
        name="Hilux −1 000 €",
        kind="AMOUNT",
        value=Decimal("1000"),
        starts_at=now - timedelta(days=1),
        ends_at=now + timedelta(days=5),
        is_active=True,
        product_ids=[v.product_id],
        category_ids=[],
    )
    catalog.save_promotion(  # expirée : ignorée
        boss,
        name="Ancienne",
        kind="PERCENT",
        value=Decimal("50"),
        starts_at=now - timedelta(days=10),
        ends_at=now - timedelta(days=5),
        is_active=True,
        product_ids=[v.product_id],
        category_ids=[],
    )
    sql = {r.pk: r.effective_price for r in catalog.annotate_prices(Product.objects.all())}
    for product_id in (v.product_id, p.product_id):
        assert sql[product_id] == catalog.get_product(product_id).price.effective_price
    assert sql[p.product_id] == Decimal("50.99")  # 59,99 − 9,00 (15 % arrondi au centime)
    assert sql[v.product_id] == Decimal("27900.00")


def test_publication_requires_complete_product_and_ready_vehicle(boss, ref):
    v = vehicles.create_vehicle(
        boss,
        title="Hilux",
        category_id=ref["vleaf"].pk,
        list_price=Decimal("20000"),
        data={"model_id": ref["model"].pk, "condition": "NEW"},
    )
    with pytest.raises(BusinessRuleViolation) as exc:
        catalog.publish_product(boss, product_id=v.product_id)
    assert "photo" in exc.value.message and "prêt à la vente" in exc.value.message
    ready = ready_vehicle(boss, ref, vin="JTFDE626000999999")
    catalog.publish_product(boss, product_id=ready.product_id)
    assert catalog.get_product(ready.product_id).is_public


def test_category_must_be_a_leaf_and_of_same_kind(boss, ref):
    with pytest.raises(BusinessRuleViolation):
        parts.create_part(boss, title="x", category_id=ref["proot"].pk, data={"condition": "NEW"})
    with pytest.raises(BusinessRuleViolation):
        parts.create_part(boss, title="x", category_id=ref["vleaf"].pk, data={"condition": "NEW"})


def test_catalog_manager_cannot_set_prices(ctx_for, ref):
    cat = ctx_for(make_staff("cat@example.test", "GESTIONNAIRE_CATALOGUE"))
    with pytest.raises(BusinessRuleViolation):
        parts.create_part(
            cat,
            title="Filtre",
            category_id=ref["pleaf"].pk,
            list_price=Decimal("12"),
            data={"condition": "NEW"},
        )
    p = parts.create_part(cat, title="Filtre", category_id=ref["pleaf"].pk, data={"condition": "NEW"})
    with pytest.raises(PermissionDenied):
        catalog.change_price(cat, product_id=p.product_id, list_price=Decimal("12"))


def test_slug_change_keeps_old_slug_for_redirect(boss, ref):
    p = parts.create_part(
        boss, title="Disque de frein", category_id=ref["pleaf"].pk, data={"condition": "NEW"}
    )
    product = catalog.get_product(p.product_id)
    parts.update_part(
        boss,
        part_id=p.pk,
        expected_version=p.version,
        product_version=product.version,
        title=product.title,
        category_id=ref["pleaf"].pk,
        description="",
        slug="disque-de-frein-ventile",
        data={"condition": "NEW"},
    )
    found, redirect = catalog.product_by_slug(product.slug)
    assert found is None and redirect == "disque-de-frein-ventile"


def test_product_kind_is_enforced_by_composite_key(boss, ref):
    p = parts.create_part(boss, title="Rotule", category_id=ref["pleaf"].pk, data={"condition": "NEW"})
    from apps.vehicles.models import Vehicle

    with pytest.raises(IntegrityError), transaction.atomic():
        Vehicle.objects.create(product_id=p.product_id, model_id=ref["model"].pk, condition="NEW")
        from django.db import connection

        connection.check_constraints()


def test_image_is_reencoded_and_variants_built(boss, ref, django_capture_on_commit_callbacks):
    p = parts.create_part(
        boss, title="Alternateur", category_id=ref["pleaf"].pk, data={"condition": "USED"}, unique_item=True
    )
    with django_capture_on_commit_callbacks(execute=True):
        img = catalog.add_image(
            boss, product_id=p.product_id, data=png_bytes(size=(800, 600)), alt_text="Alternateur côté poulie"
        )
    img.refresh_from_db()
    assert set(img.variants) == {"avif", "webp"} and "320" in img.variants["webp"]
    with pytest.raises(BusinessRuleViolation):
        catalog.add_image(boss, product_id=p.product_id, data=b"%PDF-1.4 pas une image", alt_text="x")


def test_search_finds_accents_references_and_typos(boss, ref):
    v = ready_vehicle(boss, ref)
    catalog.publish_product(boss, product_id=v.product_id)
    p = parts.create_part(
        boss,
        title="Plaquettes de frein avant",
        category_id=ref["pleaf"].pk,
        list_price=Decimal("45"),
        data={"brand_id": ref["brand"].pk, "condition": "NEW"},
        references=[("OEM", "04465-0K240")],
    )
    catalog.add_image(boss, product_id=p.product_id, data=png_bytes(), alt_text="Plaquettes")
    catalog.publish_product(boss, product_id=p.product_id)
    assert v.product_id in catalog.search_product_ids("toyota hilux")
    assert p.product_id in catalog.search_product_ids("plaquette frein")
    assert p.product_id in catalog.search_product_ids("044650K240")
    assert p.product_id in parts.product_ids_by_reference("04465 0k240")
    assert v.product_id in catalog.search_product_ids("hilus")  # faute légère
