from datetime import timedelta

from django.conf import settings
from django.db import models

from apps.core.models.base import VersionedModel

MFA_ENROLLMENT_WINDOW = timedelta(hours=72)


def mfa_enrollment_deadline():
    """Délai laissé à un nouveau collaborateur pour activer sa double authentification."""
    from apps.core import time

    return time.now() + MFA_ENROLLMENT_WINDOW


class StaffProfile(VersionedModel):
    """Profil collaborateur (SPEC §6.2). Sans profil actif, pas d'accès à /gestion/."""

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="staff_profile"
    )
    employee_reference = models.CharField("matricule", max_length=30, unique=True)
    department = models.CharField("service", max_length=80, blank=True)
    is_active = models.BooleanField("actif", default=True)
    max_discount_rate = models.DecimalField(
        "plafond de remise",
        max_digits=5,
        decimal_places=4,
        null=True,
        blank=True,
        help_text="Taux entre 0 et 1. Vide : plafond global.",
    )
    # Sans 2FA, l'accès à /gestion/ ne sert qu'à l'activer, et seulement jusqu'à cette date : un mot de
    # passe dérobé plus tard ne permet pas d'enrôler le téléphone d'un tiers. Réinvitation pour rouvrir.
    mfa_enrollment_until = models.DateTimeField(
        "activation de la 2FA possible jusqu'au", default=mfa_enrollment_deadline
    )

    class Meta:
        verbose_name = "profil collaborateur"
        verbose_name_plural = "profils collaborateurs"
        constraints = [
            models.CheckConstraint(
                condition=models.Q(max_discount_rate__isnull=True)
                | models.Q(max_discount_rate__gte=0, max_discount_rate__lte=1),
                name="staff_max_discount_rate_range",
            )
        ]

    def __str__(self) -> str:
        return f"{self.employee_reference} — {self.user}"
