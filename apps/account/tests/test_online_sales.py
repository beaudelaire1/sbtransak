"""Lot 4 (SPEC §14.2) : panier, commande en ligne, espace client, favoris, rétractation, isolation."""

from __future__ import annotations

import json
import re
from datetime import timedelta
from decimal import Decimal

import pytest
from django.core import mail
from django.urls import reverse

from apps.billing import api as billing
from apps.billing.tests.fixtures import configure_billing, deliver_all, person, reference
from apps.catalog import api as catalog
from apps.content import api as content
from apps.core import api as core
from apps.core.events import dispatch_pending
from apps.core.usecase import UseCaseContext
from apps.inventory import api as inventory
from apps.notifications.models import EmailMessage, Notification
from apps.notifications.services.send_email import send_email
from apps.parties import api as parties
from apps.parties.models import CustomerAccount
from apps.sales import api as sales
from apps.sales.models import Order
from conftest import make_staff, make_user

pytestmark = pytest.mark.django_db


@pytest.fixture
def boss_user():
    return make_staff("boss@example.test", "DIRECTION")


@pytest.fixture
def shop(boss_user, ctx_for):
    """Une pièce publiée en stock (3), des CGV publiées, la facturation paramétrée."""
    boss = ctx_for(boss_user)
    ref = reference(boss)
    configure_billing(boss)
    part = published_part(boss, ref, quantity=3)
    content.save_legal_draft(boss, kind="CGV", body="Conditions générales de vente.")
    content.publish_legal_draft(boss, kind="CGV")
    return {"boss": boss, "ref": ref, "part": part, "sku": catalog.get_product(part.product_id).sku}


def published_part(boss, ref, *, quantity=3):
    from apps.catalog.tests.fixtures import png_bytes
    from apps.parts import api as parts

    part = parts.create_part(
        boss,
        title="Plaquettes AV",
        category_id=ref["pleaf"].pk,
        list_price=Decimal("50.00"),
        data={"brand_id": ref["brand"].pk, "condition": "NEW"},
    )
    inventory.adjust_stock(
        boss,
        product_id=part.product_id,
        tracking="BULK",
        delta=quantity,
        reason="INITIAL",
        comment="Stock initial",
        unit_cost=Decimal("20.00"),
    )
    catalog.add_image(boss, product_id=part.product_id, data=png_bytes(), alt_text="Plaquettes")
    catalog.publish_product(boss, product_id=part.product_id)
    return part


def _checkout(client, *, key="k1", total="100.00"):
    return client.post(
        reverse("storefront:checkout"),
        {
            "accept_cgv": "on",
            "cgv_version": str(content.current_legal_version_id("CGV")),
            "expected_total": total,
            "idempotency_key": key,
            "notes": "Retrait samedi",
        },
    )


def _send_all():
    dispatch_pending()
    for msg in EmailMessage.objects.exclude(status="SENT"):
        assert send_email(str(msg.pk)) == "SENT", msg.error


def _logged(client, email="lea@example.test", **extra):
    user = make_user(email, first_name="Léa", last_name="Martin", **extra)
    client.force_login(user)
    return user


# --- Panier -----------------------------------------------------------------------------------


def test_guest_cart_is_merged_at_login_and_recomputed(client, shop):
    client.post(reverse("storefront:cart_add"), {"sku": shop["sku"], "quantity": 2})
    page = client.get(reverse("storefront:cart")).content.decode()
    assert "Plaquettes AV" in page and "100,00" in page
    user = _logged(client)
    client.get(reverse("storefront:cart"))  # première page après connexion : rattachement et fusion
    party_id = parties.party_id_for_user(user.pk)
    view = sales.cart_view(session_key=None, customer_id=party_id)
    assert view.count == 2 and view.total == Decimal("100.00")
    assert "cart_token" not in client.session


def test_cart_refuses_vehicles_and_more_than_stock(client, shop):
    from apps.billing.tests.fixtures import stocked_vehicle
    from apps.catalog.tests.fixtures import png_bytes

    v = stocked_vehicle(shop["boss"], shop["ref"])
    catalog.add_image(shop["boss"], product_id=v.product_id, data=png_bytes(), alt_text="Hilux")
    catalog.publish_product(shop["boss"], product_id=v.product_id)
    client.post(reverse("storefront:cart_add"), {"sku": catalog.get_product(v.product_id).sku})
    client.post(reverse("storefront:cart_add"), {"sku": shop["sku"], "quantity": 9})
    token = client.session["cart_token"]
    assert sales.cart_view(session_key=token, customer_id=None).lines == ()


def test_cart_flags_lines_that_became_unavailable(client, shop):
    client.post(reverse("storefront:cart_add"), {"sku": shop["sku"], "quantity": 3})
    inventory.adjust_stock(
        shop["boss"],
        product_id=shop["part"].product_id,
        tracking="BULK",
        delta=-2,
        reason="BREAKAGE",
        comment="Casse",
    )
    view = sales.cart_view(session_key=client.session["cart_token"], customer_id=None)
    assert not view.orderable and "Plus que 1" in view.lines[0].problem


# --- Commande en ligne ------------------------------------------------------------------------


def test_online_order_is_submitted_with_cgv_ip_and_held_stock(client, shop):
    user = _logged(client)
    client.post(reverse("storefront:cart_add"), {"sku": shop["sku"], "quantity": 2})
    assert client.get(reverse("storefront:checkout")).status_code == 200
    r = _checkout(client)
    order = Order.objects.get()
    assert r["Location"] == reverse("account:order", args=[order.number])
    assert order.status == "SUBMITTED" and order.source == "WEB"
    assert order.cgv_version_id == content.current_legal_version_id("CGV")
    assert order.accepted_ip == "127.0.0.1" and order.total == Decimal("100.00")
    line = order.lines.get()
    state, qty, expires = inventory.allocation_states([line.allocation_id])[line.allocation_id]
    hours = core.sales_settings().online_allocation_hours
    assert state == "ACTIVE" and qty == 2 and expires is not None
    assert timedelta(hours=hours - 1) < expires - order.submitted_at <= timedelta(hours=hours, minutes=1)
    assert inventory.availability_for([shop["part"].product_id])[shop["part"].product_id].available == 1
    # double clic : même clé, aucune deuxième commande
    _checkout(client)
    assert Order.objects.count() == 1
    assert sales.cart_count(session_key=None, customer_id=parties.party_id_for_user(user.pk)) == 0
    _send_all()
    assert any(m.subject == f"Commande {order.number} reçue" for m in mail.outbox)
    assert Notification.objects.filter(kind="sales.order_submitted").exists()


def test_checkout_requires_login_cgv_and_unchanged_price(client, shop):
    client.post(reverse("storefront:cart_add"), {"sku": shop["sku"]})
    assert client.get(reverse("storefront:checkout")).status_code == 302  # anonyme : connexion
    _logged(client)
    client.post(reverse("storefront:cart_add"), {"sku": shop["sku"]})
    r = client.post(
        reverse("storefront:checkout"),
        {
            "cgv_version": str(content.current_legal_version_id("CGV")),
            "expected_total": "50.00",
            "idempotency_key": "x",
        },
    )
    assert r.status_code == 422 and not Order.objects.exists()
    r = _checkout(client, key="y", total="40.00")  # le prix affiché n'est plus le bon
    assert r.status_code == 422 and "prix a changé" in r.content.decode()
    assert not Order.objects.exists()
    assert inventory.availability_for([shop["part"].product_id])[shop["part"].product_id].available == 3


def test_checkout_form_posts_back_its_own_hidden_fields(client, shop):
    """Régression : le total caché était rendu « 50,00 » (localisé) et la commande refusée."""
    _logged(client)
    client.post(reverse("storefront:cart_add"), {"sku": shop["sku"]})
    page = client.get(reverse("storefront:checkout")).content.decode()
    fields = dict(re.findall(r'<input type="hidden" name="(\w+)" value="([^"]*)"', page))
    assert fields["expected_total"] == "50.00"
    fields.update(accept_cgv="on")
    r = client.post(reverse("storefront:checkout"), fields)
    assert r.status_code == 302 and Order.objects.count() == 1


def test_staff_confirms_online_order_and_hold_becomes_firm(client, shop, boss_user):
    _logged(client)
    client.post(reverse("storefront:cart_add"), {"sku": shop["sku"], "quantity": 2})
    _checkout(client)
    order = Order.objects.get()
    sales.confirm_order(shop["boss"], order_id=order.pk)
    order.refresh_from_db()
    line = order.lines.get()
    state, qty, expires = inventory.allocation_states([line.allocation_id])[line.allocation_id]
    assert order.status == "CONFIRMED" and state == "ACTIVE" and qty == 2 and expires is None
    assert inventory.availability_for([shop["part"].product_id])[shop["part"].product_id].available == 1


def test_order_journey_is_driven_from_the_order_page_and_seen_by_the_customer(client, shop, boss_user):
    """Régression : une commande remise restait « Confirmée » dans l'espace client."""
    from django.test import Client

    _logged(client)
    client.post(reverse("storefront:cart_add"), {"sku": shop["sku"]})
    _checkout(client, total="50.00")
    order = Order.objects.get()
    detail = reverse("account:order", args=[order.number])
    assert "En attente de confirmation" in client.get(detail).content.decode()

    staff = Client()
    staff.force_login(boss_user)
    page = reverse("backoffice:order", args=[order.pk])
    assert "Confirmer la commande" in staff.get(page).content.decode()
    staff.post(reverse("backoffice:order_action", args=[order.pk, "confirmer"]))
    assert "Lancer la préparation" in staff.get(page).content.decode()
    assert "Confirmée, en préparation" in client.get(detail).content.decode()

    line = sales.order(order.pk).lines[0]
    r = staff.post(reverse("backoffice:order_action", args=[order.pk, "preparer"]), {f"x-{line.id}": 1})
    assert r["Location"] == page
    fulfillment = sales.fulfillments(order_id=order.pk)[0]
    assert "Commande prête : prévenir le client" in staff.get(page).content.decode()
    r = staff.post(
        reverse("backoffice:fulfillment_action", args=[fulfillment.id, "prete"]), {"retour": "commande"}
    )
    assert r["Location"] == page
    staff_page = staff.get(page).content.decode()
    assert (
        "Encaisser avant la remise" in staff_page and "Confirmer le retrait par le client" not in staff_page
    )
    assert "Prête à retirer" in client.get(detail).content.decode()

    # Remise après paiement complet (BR-14 étendue) : le solde est encaissé au comptoir.
    staff.post(
        reverse("backoffice:order_action", args=[order.pk, "reglement"]),
        {"amount": "50.00", "method": "CARD", "reference": "", "idempotency_key": "journey-1"},
    )
    assert billing.order_finance(order.pk).balance == 0
    staff_page = staff.get(page).content.decode()
    assert "Confirmer le retrait par le client" in staff_page and "Dérogation" not in staff_page

    staff.post(
        reverse("backoffice:fulfillment_action", args=[fulfillment.id, "remettre"]),
        {"recipient_name": "Léa Martin", "retour": "commande"},
    )
    customer_page = client.get(detail).content.decode()
    assert "Retirée" in customer_page and 'aria-current="step"' in customer_page
    assert "Retirée" in client.get(reverse("account:orders")).content.decode()
    assert "Facturer les articles remis" in staff.get(page).content.decode()


def test_expired_hold_is_reallocated_at_confirmation_or_refused(client, shop):
    from apps.inventory.models import Allocation
    from apps.inventory.tasks import expire_allocations

    _logged(client)
    client.post(reverse("storefront:cart_add"), {"sku": shop["sku"], "quantity": 2})
    _checkout(client)
    order = Order.objects.get()
    Allocation.objects.update(expires_at=core_time_past())
    expire_allocations.call()
    _send_all()
    assert Notification.objects.filter(kind="inventory.allocation_expired").exists()
    # Quelqu'un achète au comptoir entre-temps : la confirmation échoue explicitement.
    other = person(shop["boss"], last_name="Comptoir")
    from apps.billing.tests.fixtures import confirmed_order

    confirmed_order(shop["boss"], other, [(shop["part"].product_id, 2)])
    with pytest.raises(Exception, match="disponible"):
        sales.confirm_order(shop["boss"], order_id=order.pk)
    order.refresh_from_db()
    assert order.status == "SUBMITTED"


def core_time_past():
    from apps.core import time

    return time.now() - timedelta(minutes=1)


def test_reject_and_customer_cancel_release_stock_and_tell_the_customer(client, shop):
    _logged(client)
    for key in ("a", "b"):
        client.post(reverse("storefront:cart_add"), {"sku": shop["sku"]})
        _checkout(client, key=key, total="50.00")
    first, second = Order.objects.order_by("created_at")
    sales.reject_order(shop["boss"], order_id=first.pk, reason="Pièce réservée à un garage")
    r = client.post(reverse("account:order_cancel", args=[second.number]), {"reason": "Erreur"})
    assert r.status_code == 302
    first.refresh_from_db()
    second.refresh_from_db()
    assert (first.status, second.status) == ("REJECTED", "CANCELLED")
    assert inventory.availability_for([shop["part"].product_id])[shop["part"].product_id].available == 3
    _send_all()
    subjects = {m.subject for m in mail.outbox}
    assert f"Commande {first.number} rejetée" in subjects and f"Commande {second.number} annulée" in subjects


def test_customer_cannot_cancel_a_confirmed_order(client, shop):
    _logged(client)
    client.post(reverse("storefront:cart_add"), {"sku": shop["sku"]})
    _checkout(client, total="50.00")
    order = Order.objects.get()
    sales.confirm_order(shop["boss"], order_id=order.pk)
    client.post(reverse("account:order_cancel", args=[order.number]))
    order.refresh_from_db()
    assert order.status == "CONFIRMED"


# --- Rattachement du compte (PTY-02) ----------------------------------------------------------


def test_web_account_attaches_to_existing_customer_by_verified_email(client, shop):
    existing = person(shop["boss"], last_name="Martin")  # martin@example.test, client du comptoir
    user = make_user("martin@example.test")
    client.force_login(user)
    client.get(reverse("account:home"))
    assert CustomerAccount.objects.get(user=user).party_id == existing.pk
    other = make_user("nouveau@example.test")
    client.force_login(other)
    client.get(reverse("account:home"))
    link = CustomerAccount.objects.get(user=other)
    assert link.party_id != existing.pk and link.attached_by == "CREATED"


def test_unverified_email_gets_no_customer(client, shop):
    from apps.identity.models import User

    user = User.objects.create_user("pasverifie@example.test", "x" * 16)
    client.force_login(user)
    assert client.get(reverse("account:orders")).status_code == 302
    assert not CustomerAccount.objects.exists()


# --- Isolation entre clients (ACC-06, §14.3 sécurité) -----------------------------------------


def test_customer_a_never_sees_customer_b_documents(client, shop):
    boss = shop["boss"]
    _logged(client, "a@example.test")
    client.post(reverse("storefront:cart_add"), {"sku": shop["sku"]})
    _checkout(client, total="50.00")
    order_a = Order.objects.get()
    sales.confirm_order(boss, order_id=order_a.pk)
    deliver_all(boss, order_a.pk)
    inv = billing.issue_invoice(boss, invoice_id=billing.prepare_invoice(boss, order_id=order_a.pk).pk)
    party_a = order_a.customer_id
    quote = sales.create_quote(boss, customer_id=party_a)
    sales.set_quote_line(boss, quote_id=quote.pk, product_id=shop["part"].product_id, quantity=1)
    sales.send_quote(boss, quote_id=quote.pk)
    addr = parties.save_address(boss, party_id=party_a, line1="1 rue A", postal_code="97300", city="Cayenne")

    _logged(client, "b@example.test")
    for url in [
        reverse("account:order", args=[order_a.number]),
        reverse("account:withdrawal", args=[order_a.number]),
        reverse("account:quote", args=[quote.number]),
        reverse("account:quote_pdf", args=[quote.number, 1]),
        reverse("account:invoice_pdf", args=[inv.number]),
        reverse("account:address_edit", args=[addr.pk]),
    ]:
        assert client.get(url).status_code == 404, url
    for url in [
        reverse("account:order_cancel", args=[order_a.number]),
        reverse("account:quote", args=[quote.number]),
        reverse("account:address_remove", args=[addr.pk]),
    ]:
        assert client.post(url).status_code == 404, url
    for url in [reverse("account:orders"), reverse("account:invoices"), reverse("account:quotes")]:
        page = client.get(url).content.decode()
        assert order_a.number not in page and inv.number not in page and quote.number not in page
    export = json.loads(client.get(reverse("account:data") + "?format=json").content)
    assert order_a.number not in json.dumps(export)
    # Les use cases eux-mêmes refusent l'objet d'autrui, quel que soit l'écran.
    intruder = UseCaseContext(actor=make_user("c@example.test"), ip="127.0.0.1")
    parties.attach_web_account(intruder, email_verified=True)
    with pytest.raises(Order.DoesNotExist):
        sales.cancel_my_order(intruder, order_id=order_a.pk)


def test_draft_quotes_are_hidden_and_customer_accepts_the_sent_one(client, shop):
    user = _logged(client)
    client.get(reverse("account:home"))
    party_id = parties.party_id_for_user(user.pk)
    draft = sales.create_quote(shop["boss"], customer_id=party_id)
    sent = sales.create_quote(shop["boss"], customer_id=party_id)
    sales.set_quote_line(shop["boss"], quote_id=sent.pk, product_id=shop["part"].product_id, quantity=1)
    sales.send_quote(shop["boss"], quote_id=sent.pk)
    sent.refresh_from_db()
    draft.refresh_from_db()
    page = client.get(reverse("account:quotes")).content.decode()
    assert sent.number in page and draft.number not in page
    assert client.get(reverse("account:quote", args=[draft.number])).status_code == 404
    client.post(reverse("account:quote", args=[sent.number]))
    sent.refresh_from_db()
    assert sent.status == "ACCEPTED"
    _send_all()
    assert Notification.objects.filter(kind="sales.quote_accepted").exists()
    quote_mail = next(m for m in mail.outbox if m.subject.startswith("Votre devis"))
    assert reverse("account:quote", args=[sent.number]) in quote_mail.body


# --- Rétractation (SAL-16) --------------------------------------------------------------------


def _delivered_web_order(client, shop):
    _logged(client)
    client.post(reverse("storefront:cart_add"), {"sku": shop["sku"], "quantity": 2})
    _checkout(client)
    order = Order.objects.get()
    sales.confirm_order(shop["boss"], order_id=order.pk)
    deliver_all(shop["boss"], order.pk)
    return order


def test_withdrawal_stays_closed_while_d01_is_pending(client, shop):
    order = _delivered_web_order(client, shop)
    page = client.get(reverse("account:withdrawal", args=[order.number])).content.decode()
    assert "vente" in page and "Envoyer ma rétractation" not in page
    client.post(reverse("account:withdrawal", args=[order.number]), {})
    assert not sales.customer_returns(order_id=order.pk)


def test_withdrawal_within_fourteen_days_when_distance_selling(client, shop):
    gate = core.get_gate("D-01")
    core.decide_gate(
        shop["boss"],
        code="D-01",
        decision="Vente à distance",
        parameters={"distance_selling": True},
        expected_version=gate.version,
    )
    order = _delivered_web_order(client, shop)
    line = order.lines.get()
    r = client.post(
        reverse("account:withdrawal", args=[order.number]), {f"q-{line.pk}": 1, "comment": "Trop"}
    )
    assert r.status_code == 302
    (ret,) = sales.customer_returns(order_id=order.pk)
    assert ret.reason == "WITHDRAWAL" and ret.withdrawal_deadline is not None
    _send_all()
    assert any(m.subject.startswith("Rétractation enregistrée") for m in mail.outbox)
    # Une seconde demande est refusée.
    client.post(reverse("account:withdrawal", args=[order.number]), {f"q-{line.pk}": 1})
    assert len(sales.customer_returns(order_id=order.pk)) == 1


# --- Favoris et alertes (ACC-04) --------------------------------------------------------------


def test_favorites_and_price_drop_alert_only_with_consent(client, shop):
    from apps.catalog.services.products import change_price

    consenting = _logged(client, "alerte@example.test")
    client.post(reverse("account:favorite"), {"sku": shop["sku"], "action": "add"})
    client.post(reverse("account:profile"), {"form": "alerts", "price_alerts": "on"})
    _logged(client, "silence@example.test")
    client.post(reverse("account:favorite"), {"sku": shop["sku"], "action": "add"})
    assert len(catalog.users_following(shop["part"].product_id)) == 2
    change_price(shop["boss"], product_id=shop["part"].product_id, list_price=Decimal("45.00"))
    _send_all()
    drops = [m for m in mail.outbox if m.subject.startswith("Baisse de prix")]
    assert [m.to for m in drops] == [[consenting.email]]
    client.post(reverse("account:favorite"), {"sku": shop["sku"], "action": "remove"})
    assert len(catalog.users_following(shop["part"].product_id)) == 1


# --- Données personnelles (ACC-05) ------------------------------------------------------------


def test_export_and_close_account(client, shop):
    user = _logged(client)
    client.post(
        reverse("account:addresses"),
        {"line1": "2 rue des Palmistes", "postal_code": "97300", "city": "Cayenne", "country": "France"},
    )
    data = json.loads(client.get(reverse("account:data") + "?format=json").content)
    assert data["compte"]["email"] == user.email
    assert data["client"]["adresses"][0]["adresse"][0] == "2 rue des Palmistes"
    r = client.post(reverse("account:data"), {"confirm_email": "autre@example.test"})
    assert r.status_code == 422
    r = client.post(reverse("account:data"), {"confirm_email": user.email})
    assert r.status_code == 302
    user.refresh_from_db()
    assert not user.is_active


def test_account_pages_render(client, shop):
    _logged(client)
    client.post(reverse("storefront:cart_add"), {"sku": shop["sku"]})
    _checkout(client, total="50.00")
    order = Order.objects.get()
    for url in [
        reverse("account:home"),
        reverse("account:profile"),
        reverse("account:addresses"),
        reverse("account:favorites"),
        reverse("account:requests"),
        reverse("account:quotes"),
        reverse("account:orders"),
        reverse("account:order", args=[order.number]),
        reverse("account:invoices"),
        reverse("account:data"),
        reverse("storefront:cart"),
        reverse("storefront:part_detail", args=[catalog.get_product(shop["part"].product_id).slug]),
    ]:
        assert client.get(url).status_code == 200, url


def test_staff_reject_screen(client, shop, boss_user):
    _logged(client)
    client.post(reverse("storefront:cart_add"), {"sku": shop["sku"]})
    _checkout(client, total="50.00")
    order = Order.objects.get()
    client.force_login(boss_user)
    page = client.get(reverse("backoffice:order", args=[order.pk])).content.decode()
    assert "Rejeter la commande" in page and "CGV version 1" in page
    client.post(reverse("backoffice:order_action", args=[order.pk, "rejeter"]), {"reason": "Doublon"})
    order.refresh_from_db()
    assert order.status == "REJECTED"


def test_home_greets_by_name_never_by_email(client):
    """L'accueil salue par le prénom du client ; sans nom, jamais par l'adresse e-mail en titre."""
    import re

    from conftest import make_user

    user = make_user("un.client.avec.une.adresse.tres.longue@example.test")
    client.force_login(user)
    html = client.get(reverse("account:home")).content.decode()
    h1 = re.search(r"<h1[^>]*>(.*?)</h1>", html, re.S).group(1)
    assert "@" not in h1 and "Indiquer mon nom" in html
    from apps.parties import api as parties

    version = parties.customer(parties.party_id_for_user(user.pk)).version
    form = {"first_name": "Léa", "last_name": "Martin", "fiscal_residence": "FR", "version": version}
    assert client.post(reverse("account:profile"), form).status_code == 302
    h1 = re.search(r"<h1[^>]*>(.*?)</h1>", client.get(reverse("account:home")).content.decode(), re.S).group(
        1
    )
    assert "Léa" in h1
