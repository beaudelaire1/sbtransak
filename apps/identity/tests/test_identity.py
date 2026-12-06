import time

import pytest
from django.contrib.auth.models import Group
from django.db import IntegrityError
from django.urls import reverse

from apps.identity.domain.roles import Role
from apps.identity.middleware import ACTIVITY_KEY
from apps.identity.models import User
from conftest import make_staff, make_user

pytestmark = pytest.mark.django_db


def test_primary_key_is_uuid7(customer):
    assert customer.pk.version == 7


def test_email_is_unique_case_insensitive(customer):
    with pytest.raises(IntegrityError):
        User.objects.create(email="CLIENT@example.test")


def test_login_with_any_case(client, customer):
    from conftest import PASSWORD

    response = client.post(reverse("account_login"), {"login": "Client@Example.TEST", "password": PASSWORD})
    assert response.status_code == 302


def test_french_auth_routes():
    assert reverse("account_login") == "/connexion/"
    assert reverse("account_signup") == "/inscription/"
    assert reverse("account_reset_password") == "/mot-de-passe-oublie/"


def test_eight_roles_with_lot0_permissions():
    assert set(Group.objects.values_list("name", flat=True)) == set(Role.values)
    direction = Group.objects.get(name="DIRECTION")
    perms = {f"{p.content_type.app_label}.{p.codename}" for p in direction.permissions.all()}
    assert {"core.decide_gate", "core.manage_settings", "crm.view_all_inquiries"} <= perms
    commercial = Group.objects.get(name="COMMERCIAL").permissions.values_list("codename", flat=True)
    assert "decide_gate" not in commercial and "view_inquiry" in commercial


class TestGestionAccess:
    def test_anonymous_is_sent_to_login(self, client):
        response = client.get("/gestion/")
        assert response.status_code == 302 and response["Location"].startswith("/connexion/")

    def test_anonymous_htmx_gets_401_with_redirect(self, client):
        response = client.get("/gestion/", headers={"HX-Request": "true"})
        assert response.status_code == 401
        assert response["HX-Redirect"].startswith("/connexion/")

    def test_customer_is_refused(self, client, customer):
        client.force_login(customer)
        assert client.get("/gestion/").status_code == 403

    def test_staff_without_2fa_must_activate_it(self, client):
        client.force_login(make_staff("sans2fa@example.test", "COMMERCIAL", mfa=False))
        response = client.get("/gestion/")
        assert response.status_code == 302
        assert response["Location"].startswith(reverse("mfa_activate_totp"))

    def test_inactive_staff_profile_is_refused(self, client):
        client.force_login(make_staff("parti@example.test", "COMMERCIAL", active=False))
        assert client.get("/gestion/").status_code == 403

    def test_staff_with_2fa_gets_in(self, client, commercial):
        client.force_login(commercial)
        assert client.get("/gestion/").status_code == 200

    def test_idle_session_expires_after_30_minutes(self, client, commercial):
        client.force_login(commercial)
        assert client.get("/gestion/").status_code == 200
        session = client.session
        session[ACTIVITY_KEY] = time.time() - 31 * 60
        session.save()
        response = client.get("/gestion/")
        assert response.status_code == 302 and response["Location"].startswith("/connexion/")
        assert "_auth_user_id" not in client.session

    def test_deactivated_account_loses_session(self, client, commercial):
        client.force_login(commercial)
        User.objects.filter(pk=commercial.pk).update(is_active=False)
        assert client.get("/gestion/").status_code == 302


def test_django_admin_requires_superuser_with_2fa(client, settings):
    url = f"/{settings.ADMIN_URL}"
    superuser = make_user("root@example.test", is_superuser=True, is_staff=True)
    client.force_login(superuser)
    assert client.get(url).status_code == 302  # sans double authentification : refusé
    from allauth.mfa.models import Authenticator

    Authenticator.objects.create(user=superuser, type=Authenticator.Type.TOTP, data={"secret": "x"})
    assert client.get(url).status_code == 200
    client.force_login(make_staff("dir@example.test", "DIRECTION"))
    assert client.get(url).status_code == 302  # la direction n'a pas accès à l'admin Django
