"""`manage.py create_staff --invite` : premier super administrateur invité par e-mail, sans mot de passe."""

import re

import pytest
from allauth.mfa.models import Authenticator
from django.core import mail
from django.core.management import CommandError, call_command

from apps.core.models import AuditEntry
from apps.identity.models import User
from conftest import make_user

pytestmark = pytest.mark.django_db


def _invite(email, *, ref="ADMIN-HTON", role="SUPER_ADMIN", **extra):
    call_command("create_staff", email, "--role", role, "--ref", ref, "--invite", **extra)


def test_first_super_admin_receives_a_setup_link_and_no_password(
    client, django_capture_on_commit_callbacks, settings, monkeypatch
):
    settings.SITE_URL = "https://sbtransak.test"
    monkeypatch.setattr("getpass.getpass", lambda *a: pytest.fail("aucun mot de passe ne doit être demandé"))
    with django_capture_on_commit_callbacks(execute=True):
        _invite("admin-hton@example.test")
    user = User.objects.get(email="admin-hton@example.test")
    assert not user.has_usable_password() and user.is_superuser
    assert user.staff_profile.employee_reference == "ADMIN-HTON" and user.staff_profile.is_active
    assert list(user.groups.values_list("name", flat=True)) == ["SUPER_ADMIN"]
    assert AuditEntry.objects.get(action="staff.invite_console").actor is None
    invite = next(m for m in mail.outbox if m.to == ["admin-hton@example.test"])
    link = re.search(r"https://sbtransak\.test/\S+", invite.body).group(0)
    assert "/compte/acces/password/reset/key/" in link
    response = client.get(link.replace("https://sbtransak.test", ""), follow=True)
    assert response.status_code == 200 and "password1" in response.content.decode()


def test_existing_customer_account_is_promoted_and_loses_its_old_password(django_capture_on_commit_callbacks):
    customer = make_user("client@example.test")
    with django_capture_on_commit_callbacks(execute=True):
        _invite("client@example.test", ref="sa-002")
    customer.refresh_from_db()
    assert not customer.has_usable_password() and customer.staff_profile.employee_reference == "SA-002"


def test_account_with_mfa_is_refused():
    user = make_user("deja@example.test")
    Authenticator.objects.create(user=user, type=Authenticator.Type.TOTP, data={"secret": "x"})
    with pytest.raises(CommandError, match="double authentification"):
        _invite("deja@example.test")
    user.refresh_from_db()
    assert user.has_usable_password()


def test_reference_already_used_by_someone_else_is_refused():
    _invite("premier@example.test", ref="SA-001")
    with pytest.raises(CommandError, match="matricule"):
        _invite("second@example.test", ref="SA-001")
    assert not User.objects.filter(email="second@example.test").exists()
