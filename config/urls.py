"""Routes (SPEC.md §10). Chaque module expose ses routes dans `web/urls.py`."""

from pathlib import Path

from allauth.account import views as auth_views
from django.conf import settings
from django.contrib import admin
from django.urls import include, path, re_path
from django.views.decorators.cache import cache_control
from django.views.static import serve

urlpatterns = [
    path(settings.ADMIN_URL, admin.site.urls),
    path("compte/acces/", include("allauth.urls")),
    # Routes en français (SPEC §10.1). Déclarées après allauth : reverse() retient la dernière.
    path("connexion/", auth_views.login, name="account_login"),
    path("inscription/", auth_views.signup, name="account_signup"),
    path("deconnexion/", auth_views.logout, name="account_logout"),
    path("mot-de-passe-oublie/", auth_views.password_reset, name="account_reset_password"),
    path("compte/", include("apps.account.web.urls")),
    path("gestion/", include("apps.backoffice.web.urls")),
    path("", include("apps.core.web.urls")),
    path("", include("apps.storefront.web.urls")),
]

if settings.FILE_STORAGE == "local":
    # Photos publiques sur disque (volume `media`) quand aucun stockage objet n'est configuré.
    # Les fichiers privés (justificatifs, factures) ne sont jamais servis par cette route.
    urlpatterns.insert(
        0,
        re_path(
            r"^media/public/(?P<path>.+)$",
            cache_control(public=True, max_age=60 * 60 * 24 * 30)(serve),
            {"document_root": Path(str(settings.MEDIA_ROOT)) / "public", "show_indexes": False},
        ),
    )

handler400 = "apps.storefront.web.public.bad_request"
handler403 = "apps.storefront.web.public.permission_denied"
handler404 = "apps.storefront.web.public.page_not_found"
handler500 = "apps.storefront.web.public.server_error"
