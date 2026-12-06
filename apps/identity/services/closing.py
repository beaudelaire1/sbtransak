"""Fermeture d'un compte client à sa demande (ACC-05)."""

from __future__ import annotations

from django.core.exceptions import PermissionDenied

from apps.core.errors import BusinessRuleViolation
from apps.core.usecase import UseCaseContext, use_case
from apps.identity.models import StaffProfile, User


@use_case(public=True, audit="identity.account.close")
def close_own_account(ctx: UseCaseContext, *, confirm_email: str) -> None:
    """Le compte ne permet plus de se connecter. Les documents commerciaux et comptables restent
    conservés pour leur durée légale (SPEC §13.5) ; l'effacement du reste est traité par la direction.
    """
    user = ctx.actor
    if user is None or not user.is_authenticated:
        raise PermissionDenied("account")
    if StaffProfile.objects.filter(user_id=user.pk).exists():
        raise BusinessRuleViolation("staff", "Un compte collaborateur se ferme depuis la gestion.")
    if confirm_email.strip().lower() != user.email.lower():
        raise BusinessRuleViolation(
            "confirm", "Saisissez l'adresse e-mail du compte pour confirmer.", field="confirm_email"
        )
    User.objects.filter(pk=user.pk).update(is_active=False)
    ctx.audit(("identity.User", str(user.pk)), closed=True)
