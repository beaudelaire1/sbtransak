"""Séparation gestion / espace client : un collaborateur ne passe jamais par /compte/."""

import pytest
from django.contrib.auth.models import AnonymousUser
from django.contrib.sessions.middleware import SessionMiddleware
from django.test import RequestFactory
from django.urls import reverse

from apps.identity.adapter import AccountAdapter
from conftest import PASSWORD, make_staff

pytestmark = pytest.mark.django_db


@pytest.fixture
def staff():
    return make_staff("dir@example.test", "DIRECTION")


def _request(user, path="/connexion/"):
    request = RequestFactory().get(path)
    SessionMiddleware(lambda r: None).process_request(request)
    request.user = user or AnonymousUser()
    return request


def test_login_lands_staff_in_gestion_and_customers_in_their_area(staff, customer):
    adapter = AccountAdapter()
    assert adapter.get_login_redirect_url(_request(staff)) == reverse("backoffice:dashboard")
    assert adapter.get_login_redirect_url(_request(customer)) == reverse("account:home")
    inactive = make_staff("ancien@example.test", "COMMERCIAL", active=False)
    assert adapter.get_login_redirect_url(_request(inactive)) == reverse("account:home")


def test_password_change_returns_staff_to_gestion_security(staff, customer):
    adapter = AccountAdapter()
    assert adapter.get_password_change_redirect_url(_request(staff)) == reverse("backoffice:security")
    assert adapter.get_password_change_redirect_url(_request(customer)) == reverse("account_change_password")


@pytest.mark.parametrize(
    ("path", "target"),
    [
        ("/compte/", "backoffice:dashboard"),
        ("/compte/commandes/", "backoffice:dashboard"),
        ("/compte/securite/", "backoffice:security"),
        ("/compte/notifications/", "backoffice:notifications"),
    ],
)
def test_staff_never_sees_the_customer_area(client, staff, path, target):
    client.force_login(staff)
    response = client.get(path)
    assert response.status_code == 302 and response["Location"] == reverse(target)


def test_customer_area_unchanged_for_customers(client, customer):
    client.force_login(customer)
    assert client.get("/compte/").status_code == 200
    assert client.get("/compte/securite/").status_code == 200


def test_gestion_security_page(client, staff):
    client.force_login(staff)
    html = client.get(reverse("backoffice:security")).content.decode()
    assert "gestion-shell" in html and "Mon compte et sécurité" in html
    assert "dir@example.test" in html and "Active" in html and "DIR" in html
    assert reverse("account_change_password") in html and reverse("mfa_index") in html
    assert "/compte/securite/" not in html and 'href="/compte/"' not in html


def test_auth_pages_use_the_gestion_shell_for_staff_only(client, staff, customer):
    client.force_login(staff)
    html = client.get(reverse("account_change_password")).content.decode()
    assert "gestion-shell" in html and "Retour à mon compte et sécurité" in html
    assert "auth-shell" not in html
    client.force_login(customer)
    html = client.get(reverse("account_change_password")).content.decode()
    assert "auth-shell" in html and "gestion-shell" not in html and "Retour à mon compte" in html


def test_staff_password_change_ends_in_gestion(client, staff):
    client.force_login(staff)
    response = client.post(
        reverse("account_change_password"),
        {"oldpassword": PASSWORD, "password1": "Nouveau-mot-2-passe!", "password2": "Nouveau-mot-2-passe!"},
    )
    assert response.status_code == 302 and response["Location"] == reverse("backoffice:security")


def test_public_header_links_staff_to_gestion(client, staff, customer):
    client.force_login(staff)
    html = client.get("/").content.decode()
    assert f'href="{reverse("backoffice:dashboard")}">Gestion<' in html and ">Mon compte<" not in html
    client.force_login(customer)
    assert ">Mon compte<" in client.get("/").content.decode()


def test_dashboard_is_grouped_like_the_indicators(client, staff):
    client.force_login(staff)
    html = client.get(reverse("backoffice:dashboard")).content.decode()
    for title in ("À traiter", "Activité et stock", "Dernières demandes", "Notifications"):
        assert title in html
    assert html.count('class="card dash-card"') >= 5
    # Régression : le tableau des demandes élargissait la page sur mobile (colonnes de grille non bornées).
    assert "xl:grid-cols-[minmax(0,1.6fr)_minmax(0,1fr)]" in html


def test_django_superuser_without_staff_profile_gets_an_explicit_refusal(client):
    from apps.identity.models import User

    boss = User.objects.create_superuser("root@example.test", PASSWORD)
    client.force_login(boss)
    response = client.get("/gestion/")
    html = response.content.decode()
    assert response.status_code == 403
    assert "Espace réservé aux collaborateurs" in html and "root@example.test" in html
    assert "profil collaborateur actif" in html


def test_refusal_page_hides_pending_notifications(client, customer):
    """Régression : « Connexion réussie » s'affichait par-dessus le « 403 » de la page de refus."""
    client.post(reverse("account_login"), {"login": customer.email, "password": PASSWORD})
    html = client.get("/gestion/").content.decode()
    assert "Espace réservé aux collaborateurs" in html and "réussie" not in html
    assert "réussie" not in client.get("/").content.decode()  # consommée, pas reportée


def test_notifications_are_a_dismissible_corner_stack():
    from django.template.loader import render_to_string

    html = render_to_string("components/messages.html", {"messages": ["Bonjour"]})
    assert "max-w-sm" in html and 'aria-label="Fermer la notification"' in html and '@click="hide"' in html
