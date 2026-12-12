"""Un changement de taux de TVA ne touche ni les lignes déjà chiffrées ni les factures émises."""

from decimal import Decimal

import pytest

from apps.billing import api as billing
from apps.billing.models import Invoice
from apps.billing.tests.fixtures import (
    configure_billing,
    confirmed_order,
    deliver_all,
    person,
    reference,
    stocked_part,
)
from apps.core import api as core
from apps.sales.models import OrderLine
from conftest import make_staff

pytestmark = pytest.mark.django_db


@pytest.fixture
def boss(ctx_for):
    return ctx_for(make_staff("dir@example.test", "DIRECTION"))


def test_new_rate_applies_to_new_lines_only(boss):
    ref = reference(boss)
    configure_billing(boss)
    part = stocked_part(boss, ref, quantity=5, price=Decimal("50.00"))
    customer = person(boss)

    old_order = confirmed_order(boss, customer, [(part.product_id, 1)])
    deliver_all(boss, old_order.id)
    invoice = billing.issue_invoice(boss, invoice_id=billing.prepare_invoice(boss, order_id=old_order.id).pk)
    assert invoice.tax_total == 0

    core.update_tax_rates(
        boss, expected_version=core.tax_rates().version, standard=Decimal("8.50"), reduced=Decimal("2.10")
    )

    old_line = OrderLine.objects.get(order_id=old_order.id)
    assert old_line.tax_rate == 0 and old_line.line_tax == 0
    frozen = Invoice.objects.get(pk=invoice.pk)
    assert (frozen.tax_total, frozen.total, frozen.pdf_sha256) == (
        invoice.tax_total,
        invoice.total,
        invoice.pdf_sha256,
    )
    assert frozen.lines.get().tax_rate == 0

    new_order = confirmed_order(boss, customer, [(part.product_id, 1)])
    new_line = OrderLine.objects.get(order_id=new_order.id)
    assert new_line.tax_rate == Decimal("8.50")
    assert new_line.line_tax == (new_line.line_net * Decimal("0.085")).quantize(Decimal("0.01"))
    assert new_line.line_tax > 0
