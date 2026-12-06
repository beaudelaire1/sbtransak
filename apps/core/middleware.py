"""Middlewares transverses : identifiant de requête, erreurs métier."""

from __future__ import annotations

import re
import uuid

from django.core.exceptions import ObjectDoesNotExist
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import render
from django.views.defaults import page_not_found

from apps.core.context import request_id_var
from apps.core.errors import BusinessRuleViolation

_SAFE_ID = re.compile(r"^[A-Za-z0-9._-]{8,64}$")


class RequestIdMiddleware:
    """Attribue un `request_id` (ou reprend celui du proxy, si autorisé) et le renvoie dans `X-Request-ID`."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        from django.conf import settings

        # L'identifiant reçu n'est repris que si un proxy de confiance le pose (réglage explicite) :
        # sinon le client pourrait faire passer ses requêtes pour celles d'un autre dans les journaux.
        incoming = request.headers.get("X-Request-ID", "") if settings.ACCEPT_INCOMING_REQUEST_ID else ""
        request_id = incoming if _SAFE_ID.match(incoming) else uuid.uuid4().hex
        request.request_id = request_id
        token = request_id_var.set(request_id)
        try:
            response = self.get_response(request)
        finally:
            request_id_var.reset(token)
        response["X-Request-ID"] = request_id
        return response


class RequestSizeLimitMiddleware:
    """Refuse (413) une requête dont le corps annoncé dépasse `MAX_REQUEST_BYTES`, avant toute lecture.

    Les fichiers sont plafonnés à 15 Mo (core.files) et les classeurs à 5 Mo : sans cette limite, un
    corps de plusieurs gigaoctets serait d'abord écrit sur disque puis lu en mémoire.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        from django.conf import settings

        try:
            length = int(request.META.get("CONTENT_LENGTH") or 0)
        except ValueError:
            return HttpResponse("Longueur de requête invalide.", status=400)
        if length > settings.MAX_REQUEST_BYTES:
            return HttpResponse("Requête trop volumineuse.", status=413, content_type="text/plain")
        return self.get_response(request)


class BusinessErrorMiddleware:
    """Rend une `BusinessRuleViolation` non interceptée en 422 (ARCHITECTURE.md §5.17).

    Un objet introuvable ou hors du périmètre visible de l'utilisateur rend un 404 (ACC-06, CRM-09).
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        return self.get_response(request)

    def process_exception(self, request: HttpRequest, exception: Exception) -> HttpResponse | None:
        if isinstance(exception, ObjectDoesNotExist):
            return page_not_found(request, Http404())
        if not isinstance(exception, BusinessRuleViolation):
            return None
        template = "components/error_fragment.html" if getattr(request, "htmx", False) else "errors/422.html"
        return render(request, template, {"error": exception}, status=422)
