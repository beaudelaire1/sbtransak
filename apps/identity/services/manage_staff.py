"""Gestion des collaborateurs (SPEC §10.3 /gestion/utilisateurs/, §11 « Utilisateurs et rôles »)."""

from __future__ import annotations

from allauth.account.models import EmailAddress
from django.contrib.auth.models import Group
from django.contrib.sessions.models import Session

from apps.core import time
from apps.core.errors import BusinessRuleViolation
from apps.core.usecase import UseCaseContext, use_case
from apps.identity.domain.roles import Role
from apps.identity.events import StaffDeactivated, StaffInvited
from apps.identity.models import StaffProfile, User
from apps.identity.models.staff import mfa_enrollment_deadline


def _check_roles(ctx: UseCaseContext, roles: list[str]) -> list[str]:
    roles = sorted(set(roles))
    unknown = set(roles) - set(Role.values)
    if unknown:
        raise BusinessRuleViolation("unknown_role", f"Rôle inconnu : {', '.join(sorted(unknown))}.")
    if not roles:
        raise BusinessRuleViolation("role_required", "Attribuez au moins un rôle.", field="roles")
    if Role.SUPER_ADMIN in roles and not (ctx.actor and ctx.actor.is_superuser):
        raise BusinessRuleViolation("super_admin_only", "Seul un super administrateur attribue ce rôle.")
    return roles


def _apply_roles(user: User, roles: list[str]) -> None:
    user.groups.set(Group.objects.filter(name__in=roles))
    is_super = Role.SUPER_ADMIN in roles
    if user.is_superuser != is_super:
        user.is_superuser = user.is_staff = is_super
        user.save(update_fields=["is_superuser", "is_staff", "updated_at"])


def _active_super_admins_excluding(user: User) -> int:
    return (
        User.objects.filter(is_superuser=True, is_active=True, staff_profile__is_active=True)
        .exclude(pk=user.pk)
        .count()
    )


@use_case(permission="identity.manage_users", audit="staff.invite")
def invite_staff(
    ctx: UseCaseContext,
    *,
    email: str,
    first_name: str,
    last_name: str,
    employee_reference: str,
    department: str,
    roles: list[str],
) -> User:
    """Crée un collaborateur sans mot de passe ; il le choisit via le lien reçu par e-mail."""
    email = email.strip().lower()
    roles = _check_roles(ctx, roles)
    if User.objects.filter(email__iexact=email).exists():
        raise BusinessRuleViolation("email_taken", "Un compte existe déjà avec cette adresse.", field="email")
    ref = employee_reference.strip().upper()
    if StaffProfile.objects.filter(employee_reference=ref).exists():
        raise BusinessRuleViolation("ref_taken", "Ce matricule est déjà utilisé.", field="employee_reference")
    user = User.objects.create_user(email, None, first_name=first_name.strip(), last_name=last_name.strip())
    EmailAddress.objects.create(user=user, email=email, verified=True, primary=True)
    StaffProfile.objects.create(user=user, employee_reference=ref, department=department.strip())
    _apply_roles(user, roles)
    ctx.audit(user, email=email, roles=roles, employee_reference=ref)
    ctx.emit(StaffInvited(user_id=user.pk, invited_by_id=ctx.actor.pk if ctx.actor else None))
    return user


@use_case(public=True, audit="staff.invite_console")
def invite_staff_from_console(
    ctx: UseCaseContext,
    *,
    email: str,
    employee_reference: str,
    roles: list[str],
    first_name: str = "",
    last_name: str = "",
) -> User:
    """Invitation par e-mail depuis la console du serveur (`manage.py create_staff --invite`).

    Réservé à l'exploitant qui a accès au terminal du conteneur, notamment pour le premier super
    administrateur, que personne ne peut encore inviter depuis /gestion/. Jamais branché à une vue.
    Aucun mot de passe n'est saisi ni transmis : le compte n'en a pas d'utilisable tant que son
    titulaire ne l'a pas choisi avec le lien reçu (comme `invite_staff`), puis la 2FA est exigée.
    Un compte existant (inscrit comme client, par exemple) est promu, sauf s'il a déjà une 2FA :
    le titulaire a alors un mot de passe et ne doit pas en perdre l'usage.
    """
    from allauth.mfa.utils import is_mfa_enabled

    email = email.strip().lower()
    roles = sorted(set(roles))
    unknown = set(roles) - set(Role.values)
    if not roles or unknown:
        raise BusinessRuleViolation("unknown_role", "Indiquez au moins un rôle valide.")
    ref = employee_reference.strip().upper()
    user = User.objects.select_for_update().filter(email__iexact=email).first()
    if StaffProfile.objects.filter(employee_reference=ref).exclude(user=user).exists():
        raise BusinessRuleViolation("ref_taken", "Ce matricule est déjà utilisé.")
    if user is None:
        user = User.objects.create_user(
            email, None, first_name=first_name.strip(), last_name=last_name.strip()
        )
    elif is_mfa_enabled(user):
        raise BusinessRuleViolation(
            "mfa_active",
            "Ce compte a déjà une double authentification : utilisez create_staff sans --invite.",
        )
    else:
        user.set_unusable_password()
        user.save(update_fields=["password", "updated_at"])
        revoke_sessions(user)
    EmailAddress.objects.update_or_create(
        user=user, email=email, defaults={"verified": True, "primary": True}
    )
    StaffProfile.objects.update_or_create(
        user=user,
        defaults={
            "employee_reference": ref,
            "is_active": True,
            "mfa_enrollment_until": mfa_enrollment_deadline(),
        },
    )
    _apply_roles(user, roles)
    ctx.emit(StaffInvited(user_id=user.pk, invited_by_id=None))
    ctx.audit(user, email=email, roles=roles, employee_reference=ref, channel="console")
    return user


@use_case(permission="identity.manage_users", audit="staff.update_roles")
def update_staff_roles(ctx: UseCaseContext, *, user_id, roles: list[str], department: str) -> User:
    user = User.objects.select_for_update().get(pk=user_id, staff_profile__isnull=False)
    roles = _check_roles(ctx, roles)
    before = sorted(user.groups.values_list("name", flat=True))
    if user.is_superuser and Role.SUPER_ADMIN not in roles:
        if user == ctx.actor:
            raise BusinessRuleViolation(
                "self_demote", "Vous ne pouvez pas retirer votre propre rôle de super administrateur."
            )
        if _active_super_admins_excluding(user) == 0:
            raise BusinessRuleViolation(
                "last_super_admin", "Il doit rester au moins un super administrateur actif."
            )
    if Role.SUPER_ADMIN in set(roles) ^ set(before) and not ctx.actor.is_superuser:
        raise BusinessRuleViolation("super_admin_only", "Seul un super administrateur modifie ce rôle.")
    _apply_roles(user, roles)
    StaffProfile.objects.filter(user=user).update(department=department.strip(), updated_at=time.now())
    ctx.audit(user, before=before, after=roles, department=department.strip())
    return user


@use_case(permission="identity.manage_users", audit="staff.set_active")
def set_staff_active(ctx: UseCaseContext, *, user_id, active: bool) -> User:
    """Désactiver coupe immédiatement toutes les sessions du collaborateur (SPEC IDN-06)."""
    user = User.objects.select_for_update().get(pk=user_id, staff_profile__isnull=False)
    if not active:
        if user == ctx.actor:
            raise BusinessRuleViolation(
                "self_deactivate", "Vous ne pouvez pas désactiver votre propre compte."
            )
        if user.is_superuser and _active_super_admins_excluding(user) == 0:
            raise BusinessRuleViolation(
                "last_super_admin", "Il doit rester au moins un super administrateur actif."
            )
    StaffProfile.objects.filter(user=user).update(is_active=active, updated_at=time.now())
    user.is_active = active
    user.save(update_fields=["is_active", "updated_at"])
    if not active:
        revoked = revoke_sessions(user)
        ctx.emit(StaffDeactivated(user_id=user.pk))
    else:
        revoked = 0
    ctx.audit(user, active=active, sessions_revoked=revoked)
    return user


@use_case(permission="identity.manage_users", audit="staff.reinvite")
def reinvite_staff(ctx: UseCaseContext, *, user_id) -> User:
    """Nouvelle invitation d'un collaborateur qui n'a pas activé sa 2FA dans le délai.

    Le mot de passe est invalidé et ses sessions fermées : seul le titulaire de la boîte e-mail peut
    rouvrir l'accès, par le lien reçu, puis activer sa 2FA dans un nouveau délai de 72 heures.
    """
    from allauth.mfa.utils import is_mfa_enabled

    user = User.objects.select_for_update().get(pk=user_id, staff_profile__isnull=False)
    if is_mfa_enabled(user):
        raise BusinessRuleViolation(
            "mfa_active", "Ce collaborateur a déjà activé sa double authentification."
        )
    if not user.is_active:
        raise BusinessRuleViolation("inactive", "Réactivez d'abord le compte.")
    user.set_unusable_password()
    user.save(update_fields=["password", "updated_at"])
    until = mfa_enrollment_deadline()
    StaffProfile.objects.filter(user=user).update(mfa_enrollment_until=until, updated_at=time.now())
    revoked = revoke_sessions(user)
    ctx.emit(StaffInvited(user_id=user.pk, invited_by_id=ctx.actor.pk if ctx.actor else None))
    ctx.audit(user, mfa_enrollment_until=until.isoformat(), sessions_revoked=revoked)
    return user


def revoke_sessions(user: User) -> int:
    """Supprime les sessions en base de l'utilisateur. Volume faible : parcours des sessions valides."""
    revoked = 0
    for session in Session.objects.filter(expire_date__gt=time.now()).iterator():
        if str(session.get_decoded().get("_auth_user_id")) == str(user.pk):
            session.delete()
            revoked += 1
    return revoked
