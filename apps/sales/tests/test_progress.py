"""Suivi d'une commande en étapes (calcul pur, sans base)."""

from datetime import UTC, datetime, timedelta

from apps.sales.domain.progress import FulfillmentFacts, order_progress

T0 = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)


def _progress(status, *, fulfillment_status="NOT_FULFILLED", fulfillments=(), method="PICKUP", **dates):
    return order_progress(
        status=status,
        method=method,
        fulfillment_status=fulfillment_status,
        received_at=T0,
        confirmed_at=dates.get("confirmed_at"),
        completed_at=dates.get("completed_at"),
        fulfillments=list(fulfillments),
    )


def _done(p):
    return [s.key for s in p.steps if s.done]


def _current(p):
    return [s.key for s in p.steps if s.current]


def test_submitted_order_waits_for_confirmation():
    p = _progress("SUBMITTED")
    assert (
        p.headline == "En attente de confirmation"
        and _done(p) == ["received"]
        and _current(p) == ["confirmed"]
    )


def test_confirmed_then_ready_then_handed_over():
    confirmed = T0 + timedelta(hours=1)
    p = _progress("CONFIRMED", confirmed_at=confirmed)
    assert p.headline == "Confirmée, en préparation" and _current(p) == ["ready"]

    planned = FulfillmentFacts(status="PLANNED", ready_at=None, handed_over_at=None)
    assert _progress("CONFIRMED", confirmed_at=confirmed, fulfillments=[planned]).headline.startswith(
        "Confirmée"
    )

    ready_at = T0 + timedelta(hours=3)
    ready = FulfillmentFacts(status="READY", ready_at=ready_at, handed_over_at=None)
    p = _progress("CONFIRMED", confirmed_at=confirmed, fulfillments=[ready])
    assert p.headline == "Prête à retirer" and p.steps[2].at == ready_at and _current(p) == ["handed_over"]

    handed_at = T0 + timedelta(days=1)
    handed = FulfillmentFacts(status="HANDED_OVER", ready_at=ready_at, handed_over_at=handed_at)
    p = _progress("CONFIRMED", confirmed_at=confirmed, fulfillment_status="FULFILLED", fulfillments=[handed])
    assert p.headline == "Retirée" and p.tone == "ok" and p.steps[3].at == handed_at
    assert _current(p) == ["completed"]


def test_delivery_wording_and_partial_hand_over():
    handed = FulfillmentFacts(status="HANDED_OVER", ready_at=None, handed_over_at=T0)
    p = _progress(
        "CONFIRMED",
        method="LOCAL_DELIVERY",
        confirmed_at=T0,
        fulfillment_status="PARTIAL",
        fulfillments=[handed],
    )
    assert p.headline == "Livrée en partie" and p.steps[2].label == "Prête à livrer"
    assert p.steps[3].done is False  # remise partielle : l'étape « Livrée » n'est pas franchie


def test_cancelled_fulfillment_is_ignored_and_terminal_orders_have_no_current_step():
    cancelled = FulfillmentFacts(status="CANCELLED", ready_at=T0, handed_over_at=None)
    p = _progress("CONFIRMED", confirmed_at=T0, fulfillments=[cancelled])
    assert p.headline == "Confirmée, en préparation"
    p = _progress("CANCELLED", confirmed_at=T0)
    assert (
        p.headline == "Annulée"
        and p.tone == "danger"
        and _current(p) == []
        and _done(p) == ["received", "confirmed"]
    )


def test_completed_order_has_every_step_done():
    p = _progress("COMPLETED", confirmed_at=T0, fulfillment_status="FULFILLED", completed_at=T0)
    assert p.headline == "Terminée" and len(_done(p)) == 5 and _current(p) == []
