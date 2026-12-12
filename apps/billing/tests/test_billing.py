"""Lot 3 (SPEC §13) : commande mixte de bout en bout, facture, acompte, avoir, règlements, plafond espèces."""

from decimal import Decimal

import pytest
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, InternalError, ProgrammingError, transaction

from apps.billing import api as billing
from apps.billing.models import Invoice, Payment
from apps.billing.tests.fixtures import (
    configure_billing,
    confirmed_order,
    deliver_all,
    person,
    reference,
    stocked_part,
    stocked_vehicle,
)
from apps.core import api as core_api
from apps.core.errors import BusinessRuleViolation
from apps.inventory import api as inventory
from apps.parties import api as parties
from apps.sales import api as sales
from conftest import make_staff

pytestmark = pytest.mark.django_db


@pytest.fixture
def boss(ctx_for):
    return ctx_for(make_staff("dir@example.test", "DIRECTION"))


@pytest.fixture
def world(boss):
    ref = reference(boss)
    configure_billing(boss)
    return {
        "ref": ref,
        "part": stocked_part(boss, ref),
        "vehicle": stocked_vehicle(boss, ref),
        "customer": person(boss),
    }


def test_mixed_order_end_to_end(boss, world):
    """Pièce + véhicule : confirmation, réservation, acompte, solde, remise, facture finale, clôture."""
    part, vehicle = world["part"], world["vehicle"]
    order = confirmed_order(boss, world["customer"], [(part.product_id, 2), (vehicle.product_id, 1)])
    assert order.status == "CONFIRMED" and order.total == Decimal("29000.00")
    assert all(line.allocation_id for line in order.lines)
    assert inventory.availability_for([part.product_id])[part.product_id].available == 3

    deposit = billing.prepare_deposit(boss, order_id=order.id, amount=Decimal("5000"))
    deposit = billing.issue_invoice(boss, invoice_id=deposit.pk)
    assert deposit.number.startswith("AC-") and len(deposit.pdf_sha256) == 64

    billing.record_payment(
        boss, order_id=order.id, amount=Decimal("5000"), method="TRANSFER", idempotency_key="k-deposit"
    )
    assert billing.invoice(deposit.pk).outstanding == 0

    # Commande non soldée : remise refusée (SAL-14, BR-14 étendue à toute commande).
    with pytest.raises(BusinessRuleViolation) as exc:
        deliver_all(boss, order.id, pay=False)
    assert exc.value.code == "order_unpaid"

    billing.record_payment(
        boss, order_id=order.id, amount=Decimal("24000"), method="TRANSFER", idempotency_key="k-balance"
    )
    f = sales.fulfillments(order_id=order.id, status="READY")[0]
    sales.hand_over(boss, fulfillment_id=f.id, recipient_name="Léa Martin")

    final = billing.prepare_invoice(boss, order_id=order.id)
    final = billing.issue_invoice(boss, invoice_id=final.pk)
    assert final.number.startswith("FA-") and final.total == Decimal("29000.00")
    assert final.deducted_deposits == Decimal("5000.00")
    view = billing.invoice(final.pk)
    assert view.outstanding == 0 and view.amount_due == Decimal("24000.00")

    done = sales.order(order.id)
    assert done.status == "COMPLETED"
    finance = billing.order_finance(order.id)
    assert finance.payment_status == "PAID" and finance.invoicing_status == "INVOICED"
    # Coût figé à la remise et marge (§9.3).
    costs = {x.kind: x.unit_cost for x in done.lines}
    assert costs["VEHICLE"] == Decimal("21000") and costs["PART"] == Decimal("20.0000")


def _ready_parts_order(boss, world):
    order = confirmed_order(boss, world["customer"], [(world["part"].product_id, 2)])
    f = sales.plan_fulfillment(boss, order_id=order.id, quantities={order.lines[0].id: 2})
    sales.mark_ready(boss, fulfillment_id=f.pk)
    return order, f


def test_unpaid_parts_order_is_not_handed_over(boss, world):
    """BR-14 étendue (DECISIONS.md, 2026-12-11) : des pièces non soldées ne sont pas remises."""
    order, f = _ready_parts_order(boss, world)
    billing.record_payment(
        boss, order_id=order.id, amount=Decimal("60"), method="TRANSFER", idempotency_key="part-1"
    )
    with pytest.raises(BusinessRuleViolation) as exc:
        sales.hand_over(boss, fulfillment_id=f.pk, recipient_name="Léa Martin")
    assert exc.value.code == "order_unpaid" and "40" in exc.value.message
    assert sales.fulfillment(f.pk).status == "READY"
    billing.record_payment(
        boss, order_id=order.id, amount=Decimal("40"), method="TRANSFER", idempotency_key="part-2"
    )
    sales.hand_over(boss, fulfillment_id=f.pk, recipient_name="Léa Martin")
    assert sales.fulfillment(f.pk).status == "HANDED_OVER" and not sales.fulfillment(f.pk).override_reason


def test_direction_override_hands_over_unpaid_order_and_is_audited(boss, world):
    from apps.core.models import AuditEntry

    order, f = _ready_parts_order(boss, world)
    sales.hand_over(
        boss,
        fulfillment_id=f.pk,
        recipient_name="Léa Martin",
        override_reason="Client professionnel, virement J+2",
    )
    done = sales.fulfillment(f.pk)
    assert done.status == "HANDED_OVER" and done.override_reason == "Client professionnel, virement J+2"
    entry = AuditEntry.objects.get(
        entity_id=str(f.pk), changes__override="Client professionnel, virement J+2"
    )
    assert entry.changes["balance"] == "100.00"


def test_override_without_permission_is_refused(boss, world, ctx_for):
    order, f = _ready_parts_order(boss, world)
    preparer = ctx_for(make_staff("prep@example.test", "PREPARATEUR"))
    with pytest.raises(PermissionDenied):
        sales.hand_over(preparer, fulfillment_id=f.pk, recipient_name="Léa Martin", override_reason="Urgent")
    assert sales.fulfillment(f.pk).status == "READY"


def test_issued_invoice_is_immutable_in_database(boss, world):
    order = confirmed_order(boss, world["customer"], [(world["part"].product_id, 1)])
    deliver_all(boss, order.id)
    invoice = billing.issue_invoice(boss, invoice_id=billing.prepare_invoice(boss, order_id=order.id).pk)
    with pytest.raises((IntegrityError, InternalError, ProgrammingError)), transaction.atomic():
        Invoice.objects.filter(pk=invoice.pk).update(total=Decimal("1.00"))
    with pytest.raises((IntegrityError, InternalError, ProgrammingError)), transaction.atomic():
        invoice.lines.update(quantity=5)


def test_partial_invoices_sum_exactly_to_the_order(boss, world):
    ref = world["ref"]
    part = stocked_part(boss, ref, quantity=3, price=Decimal("33.33"), title="Disque")
    order = confirmed_order(boss, world["customer"], [(part.product_id, 3)])
    line = order.lines[0]
    deliver_all(boss, order.id)
    totals = []
    for _ in range(3):
        inv = billing.prepare_invoice(boss, order_id=order.id, quantities={line.id: 1})
        totals.append(billing.issue_invoice(boss, invoice_id=inv.pk).total)
    assert sum(totals) == order.total
    with pytest.raises(BusinessRuleViolation):
        billing.prepare_invoice(boss, order_id=order.id)
    numbers = list(Invoice.objects.filter(kind="INVOICE").order_by("number").values_list("number", flat=True))
    assert [n.rsplit("-", 1)[1] for n in numbers] == ["00001", "00002", "00003"]


def test_issue_needs_only_invoice_data_not_gates(boss, world):
    """D-11 et D-12 en attente : l'émission passe dès que préfixes et identité du vendeur sont saisis."""
    from django.core.cache import cache

    from apps.core.models import BusinessSettings

    assert not core_api.is_gate_decided("D-11") and not core_api.is_gate_decided("D-12")
    assert billing.issuance_problems() == []
    order = confirmed_order(boss, world["customer"], [(world["part"].product_id, 1)])
    deliver_all(boss, order.id)
    draft = billing.prepare_invoice(boss, order_id=order.id)

    BusinessSettings.objects.update(siret="")
    cache.clear()
    with pytest.raises(BusinessRuleViolation) as exc:
        billing.issue_invoice(boss, invoice_id=draft.pk)
    assert exc.value.message == "Renseignez le SIRET dans Paramètres › Entreprise."
    assert Invoice.objects.get(pk=draft.pk).number is None

    BusinessSettings.objects.update(siret="12345678901234", invoice_prefix="")
    cache.clear()
    with pytest.raises(BusinessRuleViolation) as exc:
        billing.issue_invoice(boss, invoice_id=draft.pk)
    assert "préfixe des factures" in exc.value.message

    BusinessSettings.objects.update(invoice_prefix="FAC")
    cache.clear()
    issued = billing.issue_invoice(boss, invoice_id=draft.pk)
    assert issued.number.startswith("FAC-") and issued.number.endswith("-00001")


def test_credit_note_is_capped_and_return_drafts_it(boss, world):
    part = world["part"]
    order = confirmed_order(boss, world["customer"], [(part.product_id, 2)])
    deliver_all(boss, order.id)
    invoice = billing.issue_invoice(boss, invoice_id=billing.prepare_invoice(boss, order_id=order.id).pk)
    line = invoice.lines.get()
    note = billing.prepare_credit_note(boss, invoice_id=invoice.pk, reason="Geste", quantities={line.pk: 1})
    assert note.total == Decimal("50.00")
    with pytest.raises(BusinessRuleViolation) as exc:
        billing.prepare_credit_note(boss, invoice_id=invoice.pk, reason="Encore", quantities={line.pk: 2})
    assert exc.value.code == "over_credit"
    billing.discard_invoice(boss, invoice_id=note.pk, reason="Erreur")

    # Retour client reçu : remise en stock au coût de sortie et avoir en brouillon (SAL-15).
    ret = sales.create_return(
        boss, order_id=order.id, reason="DEFECT", lines={order.lines[0].id: (1, "RESTOCK")}, comment=""
    )
    sales.receive_return(boss, return_id=ret.pk)
    from apps.billing.handlers import on_return_received

    on_return_received({"return_id": str(ret.pk), "number": ret.number}, event_id=ret.pk)
    on_return_received({"return_id": str(ret.pk), "number": ret.number}, event_id=ret.pk)  # rejouable
    drafts = Invoice.objects.filter(source_return_id=ret.pk)
    assert drafts.count() == 1 and drafts[0].total == Decimal("50.00") and drafts[0].status == "DRAFT"
    issued = billing.issue_invoice(boss, invoice_id=drafts[0].pk)
    assert issued.number.startswith("AV-")
    assert inventory.availability_for([part.product_id])[part.product_id].on_hand == 4


def test_payments_partial_multiple_overpayment_and_idempotency(boss, world):
    order = confirmed_order(boss, world["customer"], [(world["part"].product_id, 2)])
    p1 = billing.record_payment(
        boss, order_id=order.id, amount=Decimal("30"), method="CARD", idempotency_key="a"
    )
    again = billing.record_payment(
        boss, order_id=order.id, amount=Decimal("30"), method="CARD", idempotency_key="a"
    )
    assert again.pk == p1.pk and Payment.objects.count() == 1
    assert billing.order_finance(order.id).payment_status == "PARTIAL"
    with pytest.raises(BusinessRuleViolation) as exc:
        billing.record_payment(
            boss, order_id=order.id, amount=Decimal("71"), method="CARD", idempotency_key="b"
        )
    assert exc.value.code == "overpayment"
    billing.record_payment(
        boss, order_id=order.id, amount=Decimal("70"), method="TRANSFER", idempotency_key="c"
    )
    assert billing.order_finance(order.id).payment_status == "PAID"
    with pytest.raises(BusinessRuleViolation) as exc:
        billing.record_payment(
            boss, order_id=order.id, amount=Decimal("1"), method="CHEQUE", idempotency_key="d"
        )
    assert exc.value.code == "method_disabled"


def test_reversal_and_refund_caps(boss, world):
    order = confirmed_order(boss, world["customer"], [(world["part"].product_id, 2)])
    pay = billing.record_payment(
        boss, order_id=order.id, amount=Decimal("100"), method="CARD", idempotency_key="p"
    )
    deliver_all(boss, order.id)  # remise après paiement complet
    invoice = billing.issue_invoice(boss, invoice_id=billing.prepare_invoice(boss, order_id=order.id).pk)
    assert billing.invoice(invoice.pk).outstanding == 0  # règlement affecté à l'émission (BIL-07)

    reversal = billing.reverse_payment(boss, payment_id=pay.pk, reason="Erreur de saisie")
    assert reversal.amount == Decimal("-100.00")
    assert billing.invoice(invoice.pk).outstanding == Decimal("100.00")
    assert billing.net_paid(order.id) == 0
    with pytest.raises(BusinessRuleViolation):
        billing.reverse_payment(boss, payment_id=pay.pk, reason="Deux fois")
    with pytest.raises((IntegrityError, InternalError, ProgrammingError)), transaction.atomic():
        Payment.objects.filter(pk=pay.pk).update(amount=Decimal("1"))

    pay2 = billing.record_payment(
        boss, order_id=order.id, amount=Decimal("100"), method="CARD", idempotency_key="q"
    )
    assert billing.invoice(invoice.pk).outstanding == 0
    billing.refund_payment(
        boss, payment_id=pay2.pk, amount=Decimal("60"), method="CARD", reason="Geste", idempotency_key="r1"
    )
    with pytest.raises(BusinessRuleViolation) as exc:
        billing.refund_payment(
            boss,
            payment_id=pay2.pk,
            amount=Decimal("40.01"),
            method="CARD",
            reason="Trop",
            idempotency_key="r2",
        )
    assert exc.value.code == "over_refund"
    assert billing.net_paid(order.id) == Decimal("40.00")


def test_cash_ceiling_by_fiscal_residence(boss, world):
    configure_billing(boss, methods=("CASH", "CARD"))
    ref = world["ref"]
    part = stocked_part(boss, ref, quantity=2, price=Decimal("3000"), title="Moteur")
    resident = world["customer"]
    order = confirmed_order(boss, resident, [(part.product_id, 1)])
    billing.record_payment(
        boss, order_id=order.id, amount=Decimal("1000"), method="CASH", idempotency_key="c1"
    )
    with pytest.raises(BusinessRuleViolation) as exc:
        billing.record_payment(
            boss, order_id=order.id, amount=Decimal("0.01"), method="CASH", idempotency_key="c2"
        )
    assert exc.value.code == "cash_limit"
    billing.record_payment(
        boss, order_id=order.id, amount=Decimal("2000"), method="CARD", idempotency_key="c3"
    )

    visitor = person(boss, last_name="Silva", residence="OTHER")
    order2 = confirmed_order(boss, visitor, [(part.product_id, 1)])
    with pytest.raises(BusinessRuleViolation) as exc:
        billing.record_payment(
            boss, order_id=order2.id, amount=Decimal("1500"), method="CASH", idempotency_key="v1"
        )
    assert exc.value.code == "identity_required"
    parties.record_identity(boss, party_id=visitor.pk, document_type="PASSPORT", document_number="BR1234567")
    billing.record_payment(
        boss, order_id=order2.id, amount=Decimal("1500"), method="CASH", idempotency_key="v1"
    )
    assert billing.order_finance(order2.id).cash_total == Decimal("1500.00")


def test_cancel_requires_refund_and_credit_note(boss, world):
    order = confirmed_order(boss, world["customer"], [(world["part"].product_id, 1)])
    deposit = billing.issue_invoice(
        boss, invoice_id=billing.prepare_deposit(boss, order_id=order.id, amount=Decimal("20")).pk
    )
    pay = billing.record_payment(
        boss, order_id=order.id, amount=Decimal("20"), method="CARD", idempotency_key="x"
    )
    with pytest.raises(BusinessRuleViolation) as exc:
        sales.cancel_order(boss, order_id=order.id, reason="Client renonce")
    assert "Remboursez" in exc.value.message and "avoir" in exc.value.message
    note = billing.prepare_credit_note(boss, invoice_id=deposit.pk, reason="Annulation")
    billing.issue_invoice(boss, invoice_id=note.pk)
    billing.refund_payment(
        boss, payment_id=pay.pk, amount=Decimal("20"), method="CARD", reason="Annulation", idempotency_key="y"
    )
    sales.cancel_order(boss, order_id=order.id, reason="Client renonce")
    assert sales.order(order.id).status == "CANCELLED"
    assert inventory.availability_for([world["part"].product_id])[world["part"].product_id].available == 5


@pytest.mark.parametrize(
    ("role", "allowed"),
    [("COMPTABILITE", True), ("COMMERCIAL", False), ("PREPARATEUR", False), ("GESTIONNAIRE_STOCK", False)],
)
def test_issue_permission_by_role(boss, world, ctx_for, role, allowed):
    order = confirmed_order(boss, world["customer"], [(world["part"].product_id, 1)])
    deliver_all(boss, order.id)
    draft = billing.prepare_invoice(boss, order_id=order.id)
    actor = ctx_for(make_staff(f"{role.lower()}@example.test", role))
    if allowed:
        assert billing.issue_invoice(actor, invoice_id=draft.pk).status == "ISSUED"
    else:
        with pytest.raises(PermissionDenied):
            billing.issue_invoice(actor, invoice_id=draft.pk)


def test_accounting_journals(boss, world):
    order = confirmed_order(boss, world["customer"], [(world["part"].product_id, 2)])
    pay = billing.record_payment(
        boss, order_id=order.id, amount=Decimal("100"), method="CARD", idempotency_key="j"
    )
    deliver_all(boss, order.id)  # remise après paiement complet
    invoice = billing.issue_invoice(boss, invoice_id=billing.prepare_invoice(boss, order_id=order.id).pk)
    billing.refund_payment(
        boss, payment_id=pay.pk, amount=Decimal("10"), method="CARD", reason="Geste", idempotency_key="j2"
    )
    day = invoice.issue_date
    sales_rows = billing.sales_journal(day, day)
    assert sales_rows[0][1] == invoice.number and sales_rows[0][8] == "100,00"
    cash_rows = billing.cash_journal(day, day)
    assert [r[1] for r in cash_rows] == ["Règlement", "Remboursement"] and cash_rows[1][5] == "-10,00"
