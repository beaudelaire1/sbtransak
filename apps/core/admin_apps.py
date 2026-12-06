from django.contrib.admin.apps import AdminConfig


class SecureAdminConfig(AdminConfig):
    default_site = "apps.core.admin_site.SecureAdminSite"
