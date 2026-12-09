"""Site public : accueil, contact, pages d'erreur."""

from django.contrib import messages
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.template import loader
from django.views.decorators.http import require_http_methods

from apps.core import ratelimit
from apps.core.usecase import UseCaseContext, client_ip
from apps.crm import api as crm
from apps.storefront.forms import CONSENT_TEXT, ContactForm

CONTACT_LIMIT = 5
CONTACT_WINDOW = 10 * 60


def home(request: HttpRequest) -> HttpResponse:
    """Accueil (PUB-01) : recherche, véhicules mis en avant et récents, pièces populaires, promotions."""
    from apps.content import api as content
    from apps.storefront import catalogue

    context = {
        "featured": catalogue.featured_vehicles(6),
        "popular_parts": catalogue.popular_parts(8),
        "has_promotions": any(catalogue.promoted(1)),
        "hero_banners": content.live_banners("HOME_HERO"),
        "banners": content.live_banners("HOME_STRIP"),
    }
    return render(request, "storefront/home.html", context)


@require_http_methods(["GET", "POST"])
def contact(request: HttpRequest) -> HttpResponse:
    form = ContactForm(
        request.POST or None, initial={"subject": request.GET.get("sujet", "")}, remote_ip=client_ip(request)
    )
    status, code = None, 200
    if request.method == "POST":
        if not ratelimit.hit(
            f"contact:{client_ip(request)}", limit=CONTACT_LIMIT, window_seconds=CONTACT_WINDOW
        ):
            status, code = "limited", 429
        elif form.is_valid():
            if not form.is_spam():
                data = form.cleaned_data
                crm.submit_inquiry(
                    UseCaseContext.from_request(request),
                    kind=crm.InquiryKind.CONTACT,
                    channel=crm.InquiryChannel.WEB,
                    first_name=data["first_name"],
                    last_name=data["last_name"],
                    email=data["email"],
                    phone=data["phone"],
                    subject=form.subject_label(),
                    message=data["message"],
                    consent_text=CONSENT_TEXT,
                )
            status = "sent"  # un robot ne voit aucune différence
            if not request.htmx:
                messages.success(
                    request, "Merci, votre demande a bien été transmise. Nous vous recontactons rapidement."
                )
                return redirect("storefront:contact")
        else:
            code = 422
    template = "storefront/contact.html#contact-form" if request.htmx else "storefront/contact.html"
    return render(request, template, {"form": form, "status": status}, status=code)


def _error(request: HttpRequest, template: str, status: int) -> HttpResponse:
    return render(request, template, status=status)


def bad_request(request, exception=None):
    return _error(request, "errors/400.html", 400)


def permission_denied(request, exception=None):
    if getattr(request, "htmx", False):
        return HttpResponse("Accès refusé.", status=403)
    return _error(request, "errors/403.html", 403)


def page_not_found(request, exception=None):
    return _error(request, "errors/404.html", 404)


def server_error(request):
    # Gabarit autonome : aucune requête en base, aucun processeur de contexte.
    return HttpResponse(
        loader.get_template("errors/500.html").render({"request_id": getattr(request, "request_id", "")}),
        status=500,
    )
