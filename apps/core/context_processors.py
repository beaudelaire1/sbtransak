from django.conf import settings

from apps.core.api import business_info


def business(request):
    return {"business": business_info(), "ADMIN_URL": settings.ADMIN_URL}
