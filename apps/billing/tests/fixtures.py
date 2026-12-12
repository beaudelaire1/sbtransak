"""Jeu de données du lot 3 : une pièce en stock, un véhicule prêt, un client, paramètres de facturation."""

from __future__ import annotations

from decimal import Decimal

from django.core.cache import cache

from apps.catalog.tests.fixtures import ready_vehicle, reference
from apps.core import api as core
from apps.core.models import BusinessSettings
from apps.inventory import api as inventory
from apps.parties import api as parties
from apps.parts import api as parts
from apps.sales import api as sales


def configure_billing(ctx, *, methods=("CASH", "CARD", "TRANSFER")) -> None:
    """Identité du vendeur et préfixes saisis par la direction. D-11 et D-12 restent en attente :
    la facturation n'attend aucune décision (DECISIONS.md, « Facturation sans verrou D-11 / D-12 »)."""
    BusinessSettings.objects.update(
        legal_name="SB Transak Guyane SAS",
        siret="12345678901234",
        address_line="1 route de Baduel",
        postal_code="97300",
        city="Cayenne",
        invoice_prefix="FA",
        deposit_prefix="AC",
        credit_note_prefix="AV",
        payment_methods=list(methods),
    )
    cache.clear()


def stocked_part(
    ctx, ref, *, quantity=5, price=Decimal("50.00"), cost=Decimal("20.00"), title="Plaquettes AV"
):
    part = parts.create_part(
        ctx, title=title, category_id=ref["pleaf"].pk, list_price=price, data={"condition": "NEW"}
    )
    inventory.adjust_stock(
        ctx,
        product_id=part.product_id,
        tracking="BULK",
        delta=quantity,
        reason="INITIAL",
        comment="Stock initial",
        unit_cost=cost,
    )
    return part


def stocked_vehicle(ctx, ref, *, price=Decimal("28900"), vin="JTFDE626000123456"):
    v = ready_vehicle(ctx, ref, price=price, vin=vin)
    inventory.adjust_stock(
        ctx,
        product_id=v.product_id,
        tracking="SERIAL",
        delta=1,
        reason="INITIAL",
        comment="Stock initial",
        unit_cost=Decimal("21000"),
    )
    return v


def person(ctx, *, last_name="Martin", residence="FR"):
    return parties.save_customer(
        ctx,
        kind="PERSON",
        first_name="Léa",
        last_name=last_name,
        email=f"{last_name.lower()}@example.test",
        fiscal_residence=residence,
    )


def confirmed_order(ctx, customer, lines):
    """`lines` : [(product_id, quantity)]."""
    order = sales.create_order(ctx, customer_id=customer.pk)
    for product_id, quantity in lines:
        sales.set_order_line(ctx, order_id=order.pk, product_id=product_id, quantity=quantity)
    sales.confirm_order(ctx, order_id=order.pk)
    return sales.order(order.pk)


def settle(ctx, order_id, *, method: str = "") -> None:
    """Encaisse le reste à payer de la commande (virement, à défaut le premier moyen activé)."""
    from apps.billing import api as billing

    balance = billing.order_finance(order_id).balance
    if balance <= 0:
        return
    methods = core.sales_settings().payment_methods
    method = method or ("TRANSFER" if "TRANSFER" in methods else methods[0])
    billing.record_payment(
        ctx, order_id=order_id, amount=balance, method=method, idempotency_key=f"settle:{order_id}"
    )


def deliver_all(ctx, order_id, *, override_reason="", pay=True):
    """Prépare, prévient et remet toute la commande.

    Remise après paiement complet (BR-14 étendue, DECISIONS.md 2026-12-11) : le solde est encaissé
    d'abord, sauf `pay=False` (remise refusée) ou dérogation motivée (`override_reason`).
    """
    if pay and not override_reason:
        settle(ctx, order_id)
    order = sales.order(order_id)
    f = sales.plan_fulfillment(
        ctx,
        order_id=order_id,
        quantities={x.id: x.remaining_to_plan for x in order.lines if x.remaining_to_plan},
    )
    sales.mark_ready(ctx, fulfillment_id=f.pk)
    sales.hand_over(ctx, fulfillment_id=f.pk, recipient_name="Léa Martin", override_reason=override_reason)
    return f


__all__ = ["reference"]
