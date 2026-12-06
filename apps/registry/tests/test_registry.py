"""Registre des objets mobiliers (SPEC §5.9, BR-60, BR-61)."""

from decimal import Decimal

import pytest
from cryptography.exceptions import InvalidTag
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction

from apps.catalog.tests.fixtures import reference
from apps.core import crypto
from apps.core.errors import BusinessRuleViolation
from apps.parts import api as parts
from apps.procurement import api as procurement
from apps.procurement.tests.test_procurement import SELLER
from apps.registry import api as registry
from apps.registry.models import RegisterAccess, RegisterEntry
from conftest import make_staff

pytestmark = pytest.mark.django_db


@pytest.fixture
def boss(ctx_for):
    return ctx_for(make_staff("boss@example.test", "DIRECTION"))


@pytest.fixture
def entry(boss):
    ref = reference(boss)
    part = parts.create_part(
        boss,
        title="Turbo d'occasion",
        category_id=ref["pleaf"].pk,
        list_price=Decimal("450"),
        data={"condition": "USED", "condition_grade": "B"},
        unique_item=True,
    )
    purchase = procurement.record_direct_purchase(
        boss,
        kind="BUYBACK",
        product_id=part.product_id,
        price=Decimal("200"),
        payment_method="CASH",
        identification="TB-42",
        seller=SELLER,
    )
    return RegisterEntry.objects.get(pk=purchase.register_entry_id)


def test_entries_are_immutable(entry):
    with pytest.raises(IntegrityError), transaction.atomic():
        RegisterEntry.objects.filter(pk=entry.pk).update(price=Decimal("1"))
    with pytest.raises(IntegrityError), transaction.atomic():
        RegisterEntry.objects.filter(pk=entry.pk).delete()


def test_rectification_is_a_new_linked_entry(boss, entry):
    with pytest.raises(BusinessRuleViolation):
        registry.rectify_entry(
            boss,
            entry_id=entry.pk,
            reason=" ",
            description="x",
            identification="y",
            price=Decimal("1"),
            payment_method="CASH",
        )
    fixed = registry.rectify_entry(
        boss,
        entry_id=entry.pk,
        reason="Prix mal saisi",
        description=entry.description,
        identification="TB-42",
        price=Decimal("220"),
        payment_method="CASH",
    )
    assert (
        fixed.number == entry.number + 1
        and fixed.rectifies_id == entry.pk
        and fixed.source == "RECTIFICATION"
    )
    assert registry.entry(entry.pk).rectified_by == (fixed.number,)
    assert registry.entry_identity(fixed.pk).document_number == "X4RTBPFW4"  # identité reprise


def test_consultation_is_traced_and_needs_a_reason(boss, entry, ctx_for):
    with pytest.raises(BusinessRuleViolation):
        registry.log_access(boss, action="VIEW", reason="", entry_id=entry.pk)
    registry.log_access(boss, action="VIEW", reason="Contrôle de police", entry_id=entry.pk)
    access = RegisterAccess.objects.get()
    assert (
        access.actor == boss.actor and access.entry_id == entry.pk and access.reason == "Contrôle de police"
    )
    commercial = ctx_for(make_staff("com@example.test", "COMMERCIAL"))
    with pytest.raises(PermissionDenied):
        registry.log_access(commercial, action="LIST", reason="Curiosité")
    with pytest.raises(IntegrityError), transaction.atomic():
        RegisterAccess.objects.update(reason="modifié")


def test_identity_encryption_supports_key_rotation(settings):
    old = crypto.encrypt({"name": "A"}, context="t")
    settings.FIELD_ENCRYPTION_KEYS = "2:" + crypto.generate_key() + "," + settings.FIELD_ENCRYPTION_KEYS
    crypto.reset_keys()
    try:
        assert crypto.decrypt_json(old, context="t") == {"name": "A"}
        assert crypto.encrypt("x", context="t").startswith("v2:")
        with pytest.raises(InvalidTag):  # contexte différent : authentification refusée
            crypto.decrypt(old, context="autre")
    finally:
        crypto.reset_keys()


def test_purge_keeps_one_year(boss, entry, monkeypatch):
    from datetime import timedelta

    from apps.core import time
    from apps.registry.services import register

    registry.log_access(boss, action="LIST", reason="Contrôle")
    real_now = time.now()
    monkeypatch.setattr(register.time, "now", lambda: real_now + timedelta(days=300))
    assert register.purge_access_log() == 0  # moins d'un an : conservée
    monkeypatch.setattr(register.time, "now", lambda: real_now + timedelta(days=400))
    assert register.purge_access_log() == 1
    assert not RegisterAccess.objects.exists()


def test_register_pdf_export(boss, entry):
    from apps.core import api as core
    from apps.core.pdf import render_pdf

    rows = registry.entries()
    pdf = render_pdf(
        "registry/pdf/register.html",
        {
            "rows": [(e, registry.entry_identity(e.id)) for e in rows],
            "start": None,
            "end": None,
            "business": core.business_info(),
        },
    )
    assert pdf.content.startswith(b"%PDF") and len(pdf.sha256) == 64
