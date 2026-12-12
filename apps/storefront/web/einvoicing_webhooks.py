"""Notifications des plateformes de facturation électronique (cycle de vie des factures déposées).

Même principe que le webhook Stripe : POST seul, signature HMAC vérifiée par `einvoicing`, réponse
sans détail. Sans plateforme configurée, la route répond 404 : aucune notification n'est acceptée.
"""

from __future__ import annotations

import logging

from django.http import Http404, HttpRequest, HttpResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from apps.core.errors import IntegrationNotConfigured
from apps.core.usecase import client_ip
from apps.einvoicing import api as einvoicing

log = logging.getLogger(__name__)
SIGNATURE_HEADERS = {"b2brouter": "X-B2Brouter-Signature", "iopole": "X-Iopole-Signature"}


@csrf_exempt
@require_POST
def pdp_webhook(request: HttpRequest, provider: str) -> HttpResponse:
    header = SIGNATURE_HEADERS.get(provider)
    if header is None:
        raise Http404
    try:
        status = einvoicing.receive_pdp_webhook(provider, request.body, request.headers.get(header, ""))
    except IntegrationNotConfigured:
        raise Http404 from None
    except einvoicing.InvalidWebhookSignature:
        log.warning("Notification %s refusée : signature invalide (%s)", provider, client_ip(request))
        return HttpResponse("signature", status=403, content_type="text/plain")
    return HttpResponse(status=status)
