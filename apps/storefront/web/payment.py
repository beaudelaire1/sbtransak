"""Paiement en ligne (D-04, BR-43) : page de paiement aux couleurs de la marque, retour et webhook.

Le formulaire de carte est celui de Stripe (Payment Element), intégré dans notre page et habillé à la
charte : le client ne quitte jamais le site, et la carte ne transite jamais par notre serveur.

Le lien de paiement porte un jeton signé (14 jours) : il ne révèle pas l'identifiant de la commande et ne
peut pas être forgé. Le retour du navigateur n'enregistre rien ; seul le webhook signé crée le règlement.
"""

from __future__ import annotations

import logging

from django.conf import settings
from django.http import Http404, HttpRequest, HttpResponse, HttpResponseBadRequest
from django.shortcuts import render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.csp import csp_override
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods, require_POST

from apps.billing import api as billing
from apps.core import ratelimit
from apps.core.errors import BusinessRuleViolation, GateNotDecided, IntegrationNotConfigured
from apps.core.integrations import InvalidSignature
from apps.core.usecase import UseCaseContext, client_ip
from apps.sales import api as sales

log = logging.getLogger(__name__)
CHECKOUT_LIMIT = 10
CHECKOUT_WINDOW = 10 * 60
UNAVAILABLE = "Le paiement en ligne n'est pas encore disponible. Contactez-nous pour régler votre commande."


def _order_for(token: str):
    order_id = billing.order_id_from_token(token)
    if order_id is None:
        raise Http404
    try:
        return sales.order(order_id)
    except Exception as exc:  # commande supprimée ou inconnue
        raise Http404 from exc


@never_cache
@csp_override(settings.PAYMENT_CSP)
@require_http_methods(["GET", "POST"])
def pay(request: HttpRequest, token: str) -> HttpResponse:
    """Récapitulatif, puis formulaire de carte Stripe intégré dans la page (aucune redirection).

    Le POST ouvre la session de paiement et réaffiche la page avec le formulaire ; le paiement est confirmé
    par le navigateur auprès de Stripe, puis Stripe renvoie vers la page « merci ».
    """
    order = _order_for(token)
    due = billing.amount_due_online(order.id)
    available = billing.online_payment_available()
    error, client_secret = "", ""
    if request.method == "POST":
        if not ratelimit.hit(
            f"checkout:{client_ip(request)}", limit=CHECKOUT_LIMIT, window_seconds=CHECKOUT_WINDOW
        ):
            error = "Trop de tentatives. Merci de réessayer dans quelques minutes."
        else:
            # Adresse publique configurée, jamais l'en-tête Host de la requête.
            success = f"{settings.SITE_URL}{reverse('storefront:payment_success', args=[token])}"
            try:
                client_secret = billing.start_checkout(
                    UseCaseContext.from_request(request),
                    order_id=order.id,
                    return_url=f"{success}?session_id={{CHECKOUT_SESSION_ID}}",
                )
            except GateNotDecided, IntegrationNotConfigured:
                error = UNAVAILABLE
            except BusinessRuleViolation as exc:
                error = exc.message
    context = {
        "order": order,
        "due": due,
        "available": available,
        "error": error,
        "token": token,
        "client_secret": client_secret,
        "publishable_key": settings.STRIPE_PUBLISHABLE_KEY,
        "stripe_js_url": settings.STRIPE_JS_URL,
    }
    return render(request, "storefront/payment/pay.html", context, status=422 if error else 200)


@never_cache
def pay_return(request: HttpRequest, token: str, outcome: str) -> HttpResponse:
    order = _order_for(token)
    context = {
        "order": order,
        "token": token,
        "outcome": outcome,
        "due": billing.amount_due_online(order.id),
    }
    return render(request, "storefront/payment/return.html", context)


@csrf_exempt
@require_POST
def stripe_webhook(request: HttpRequest) -> HttpResponse:
    """Webhook Stripe : signature vérifiée, événement brut conservé, traitement idempotent."""
    try:
        outcome = billing.receive_webhook(request.body, request.headers.get("Stripe-Signature", ""))
    except InvalidSignature:
        log.warning("Webhook Stripe refusé : signature invalide (%s)", client_ip(request))
        return HttpResponseBadRequest("signature")
    except IntegrationNotConfigured:
        return HttpResponse(status=503)
    return HttpResponse(outcome, content_type="text/plain")
