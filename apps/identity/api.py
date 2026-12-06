"""Façade publique du module `identity`."""

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

from allauth.mfa.utils import is_mfa_enabled

from apps.identity.domain.roles import Role
from apps.identity.models import StaffProfile, User
from apps.identity.roles import sync_role_permissions
from apps.identity.services.closing import close_own_account
from apps.identity.services.manage_staff import (
    invite_staff,
    reinvite_staff,
    set_staff_active,
    update_staff_roles,
)


@dataclass(frozen=True, slots=True)
class UserRef:
    id: UUID
    email: str
    full_name: str


def get_user_ref(user_id: UUID) -> UserRef:
    u = User.objects.only("id", "email", "first_name", "last_name").get(pk=user_id)
    return UserRef(id=u.pk, email=u.email, full_name=u.get_full_name())


def is_active_staff(user) -> bool:
    """Compte actif avec un profil collaborateur actif."""
    if not (user and user.is_authenticated and user.is_active):
        return False
    return StaffProfile.objects.filter(user_id=user.pk, is_active=True).exists()


def has_verified_email(user) -> bool:
    """E-mail du compte confirmé (allauth), condition d'une commande en ligne (§7.4)."""
    from allauth.account.models import EmailAddress

    if not (user and user.is_authenticated):
        return False
    return EmailAddress.objects.filter(user_id=user.pk, email__iexact=user.email, verified=True).exists()


def has_mfa(user) -> bool:
    return bool(user and user.is_authenticated and is_mfa_enabled(user))


def can_enroll_mfa(user) -> bool:
    """Collaborateur sans 2FA encore dans son délai d'activation (72 h après l'invitation)."""
    from apps.core import time

    return StaffProfile.objects.filter(user_id=user.pk, mfa_enrollment_until__gte=time.now()).exists()


@dataclass(frozen=True, slots=True)
class SecurityOverview:
    email: str
    email_verified: bool
    has_mfa: bool
    recovery_codes_left: int | None
    last_login: object
    employee_reference: str


def security_overview(user) -> SecurityOverview:
    """État de sécurité du compte connecté, pour sa page « Mon compte et sécurité »."""
    from allauth.mfa.models import Authenticator

    codes = Authenticator.objects.filter(user_id=user.pk, type=Authenticator.Type.RECOVERY_CODES).first()
    profile = StaffProfile.objects.filter(user_id=user.pk).only("employee_reference").first()
    return SecurityOverview(
        email=user.email,
        email_verified=has_verified_email(user),
        has_mfa=has_mfa(user),
        recovery_codes_left=len(codes.wrap().get_unused_codes()) if codes else None,
        last_login=user.last_login,
        employee_reference=profile.employee_reference if profile else "",
    )


def roles_of(user) -> list[str]:
    if not (user and user.is_authenticated):
        return []
    names = set(user.groups.values_list("name", flat=True))
    return [r.label for r in Role if r.value in names]


def emails_for_role(role: str) -> list[str]:
    return list(
        User.objects.filter(groups__name=role, is_active=True, staff_profile__is_active=True).values_list(
            "email", flat=True
        )
    )


@dataclass(frozen=True, slots=True)
class StaffView:
    id: UUID
    email: str
    full_name: str
    employee_reference: str
    department: str
    roles: tuple[str, ...]
    role_labels: tuple[str, ...]
    is_active: bool
    has_mfa: bool
    last_login: object


def staff_members() -> list[StaffView]:
    from allauth.mfa.models import Authenticator

    with_mfa = set(Authenticator.objects.values_list("user_id", flat=True))
    labels = dict(Role.choices)
    users = (
        User.objects.filter(staff_profile__isnull=False)
        .select_related("staff_profile")
        .prefetch_related("groups")
        .order_by("-is_active", "last_name", "email")
    )
    result = []
    for u in users:
        names = tuple(sorted(g.name for g in u.groups.all()))
        result.append(
            StaffView(
                id=u.pk,
                email=u.email,
                full_name=u.get_full_name(),
                employee_reference=u.staff_profile.employee_reference,
                department=u.staff_profile.department,
                roles=names,
                role_labels=tuple(labels.get(n, n) for n in names),
                is_active=u.is_active and u.staff_profile.is_active,
                has_mfa=u.pk in with_mfa,
                last_login=u.last_login,
            )
        )
    return result


def get_staff(user_id: UUID) -> StaffView:
    for s in staff_members():
        if s.id == user_id:
            return s
    raise User.DoesNotExist


def password_setup_url(user_id: UUID) -> str:
    """Lien absolu pour choisir son mot de passe (lien de réinitialisation allauth, valable 1 h)."""
    from allauth.account.forms import default_token_generator
    from allauth.account.utils import user_pk_to_url_str
    from django.conf import settings
    from django.urls import reverse

    user = User.objects.get(pk=user_id)
    path = reverse(
        "account_reset_password_from_key",
        kwargs={"uidb36": user_pk_to_url_str(user), "key": default_token_generator.make_token(user)},
    )
    return f"{settings.SITE_URL}{path}"


def user_ids_for_role(role: str) -> list[UUID]:
    """Collaborateurs actifs (compte et profil) ayant ce rôle."""
    return list(
        User.objects.filter(groups__name=role, is_active=True, staff_profile__is_active=True)
        .values_list("id", flat=True)
        .distinct()
    )


def superuser_ids() -> list[UUID]:
    return list(User.objects.filter(is_superuser=True, is_active=True).values_list("id", flat=True))


def superuser_emails() -> list[str]:
    return list(User.objects.filter(is_superuser=True, is_active=True).values_list("email", flat=True))


def ensure_system_actor(email: str, *, roles: list[str], reference: str):
    """Compte technique sans mot de passe utilisable (scripts d'exploitation, données de démonstration).

    Il ne peut pas se connecter ; il sert d'acteur aux cas d'usage pour que l'audit reste attribué.
    """
    from allauth.account.models import EmailAddress
    from django.contrib.auth.models import Group

    from apps.identity.models import StaffProfile, User

    user, created = User.objects.get_or_create(email=email.lower(), defaults={"last_name": "Système"})
    if created:
        user.set_unusable_password()
        user.save(update_fields=["password"])
        EmailAddress.objects.create(user=user, email=user.email, verified=True, primary=True)
        StaffProfile.objects.create(user=user, employee_reference=reference, is_active=True)
    user.groups.set(Group.objects.filter(name__in=roles))
    return User.objects.get(pk=user.pk)  # cache de permissions vierge


__all__ = [
    "close_own_account",
    "ensure_system_actor",
    "has_verified_email",
    "Role",
    "StaffView",
    "UserRef",
    "get_staff",
    "invite_staff",
    "reinvite_staff",
    "can_enroll_mfa",
    "password_setup_url",
    "set_staff_active",
    "staff_members",
    "update_staff_roles",
    "emails_for_role",
    "get_user_ref",
    "has_mfa",
    "is_active_staff",
    "roles_of",
    "SecurityOverview",
    "security_overview",
    "superuser_emails",
    "superuser_ids",
    "sync_role_permissions",
    "user_ids_for_role",
]
