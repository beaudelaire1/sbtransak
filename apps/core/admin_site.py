"""Admin Django restreinte : SUPER_ADMIN avec double authentification (SPEC §2, ADR-007)."""

from allauth.account.decorators import secure_admin_login
from allauth.mfa.utils import is_mfa_enabled
from django.contrib import admin


class SecureAdminSite(admin.AdminSite):
    site_header = "SB Transak Guyane — administration technique"
    site_title = "SB Transak Guyane"
    index_title = "Référentiels"

    def has_permission(self, request) -> bool:
        user = request.user
        return bool(user.is_active and user.is_superuser and is_mfa_enabled(user))

    def login(self, request, extra_context=None):
        return secure_admin_login(super().login)(request, extra_context)
