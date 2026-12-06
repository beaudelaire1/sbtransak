"""Fixtures partagées (pytest-django, PostgreSQL)."""

import pytest
from allauth.account.models import EmailAddress
from allauth.mfa.models import Authenticator
from django.contrib.auth.models import Group

from apps.core.usecase import UseCaseContext
from apps.identity.models import StaffProfile, User

PASSWORD = "Motdepasse-de-test-2026"  # noqa: S105 (tests uniquement)


@pytest.fixture(autouse=True)
def _clear_cache():
    from django.core.cache import cache

    cache.clear()
    yield
    cache.clear()


def make_user(email: str = "client@example.test", **extra) -> User:
    user = User.objects.create_user(email, PASSWORD, **extra)
    EmailAddress.objects.create(user=user, email=user.email, verified=True, primary=True)
    return user


def make_staff(email: str, *roles: str, mfa: bool = True, active: bool = True) -> User:
    user = make_user(email, first_name="Camille", last_name="Test")
    StaffProfile.objects.create(user=user, employee_reference=email.split("@")[0].upper(), is_active=active)
    user.groups.set(Group.objects.filter(name__in=roles))
    if mfa:
        Authenticator.objects.create(user=user, type=Authenticator.Type.TOTP, data={"secret": "test"})
    return User.objects.get(pk=user.pk)  # cache de permissions vierge


@pytest.fixture
def customer(db):
    return make_user()


@pytest.fixture
def direction(db):
    return make_staff("direction@example.test", "DIRECTION")


@pytest.fixture
def commercial(db):
    return make_staff("commercial@example.test", "COMMERCIAL")


@pytest.fixture
def ctx_for():
    def _ctx(user=None) -> UseCaseContext:
        return UseCaseContext(actor=user, request_id="test-request", ip="127.0.0.1")

    return _ctx
