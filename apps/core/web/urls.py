from django.urls import path

from apps.core.web import public

urlpatterns = [
    path("healthz", public.healthz, name="healthz"),
    path("readyz", public.readyz, name="readyz"),
    path("media/public/<path:path>", public.public_media, name="public_media"),
    path("fichiers/<str:token>/", public.private_file, name="private_file"),
    path("securite/csp/", public.csp_report, name="csp_report"),
]
