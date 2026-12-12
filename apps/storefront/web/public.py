"""Site public : accueil, contact, pages d'erreur."""

from django.contrib import messages
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.template import loader
from django.utils.text import slugify
from django.views.decorators.http import require_http_methods

from apps.core import ratelimit
from apps.core.usecase import UseCaseContext, client_ip
from apps.crm import api as crm
from apps.storefront.forms import CONSENT_TEXT, ContactForm

CONTACT_LIMIT = 5
CONTACT_WINDOW = 10 * 60
CAROUSEL_SIZE = 10

# Marques mises en avant sur l'accueil : chaque carte ouvre le catalogue filtré sur la marque.
HOME_BRANDS = [
    {
        "name": "Mercedes-Benz",
        "city": "Stuttgart",
        "pitch": "Élégance, confort et technologie, de la compacte au SUV.",
        "image": "https://images.unsplash.com/photo-1758788047072-db1936ca3722?auto=format&fit=crop&w=1100&q=75",
        "alt": "Mercedes-AMG GT noire garée sur un parking en béton",
        "span": "md:col-span-7 md:min-h-[520px]",
    },
    {
        "name": "Audi",
        "city": "Ingolstadt",
        "pitch": "Le design net et la transmission quattro.",
        "image": "https://images.unsplash.com/photo-1606664515524-ed2f786a0bd6?auto=format&fit=crop&w=1100&q=75",
        "alt": "Audi RS 6 Avant noire vue de face",
        "span": "md:col-span-5 md:min-h-[520px]",
    },
    {
        "name": "BMW",
        "city": "Munich",
        "pitch": "Le plaisir de conduire, version sportive ou familiale.",
        "image": "https://images.unsplash.com/photo-1682242288217-2c188bd79f0a?auto=format&fit=crop&w=1100&q=75",
        "alt": "BMW coupé noire roulant sur une route",
        "span": "md:col-span-5",
    },
    {
        "name": "Renault",
        "city": "Boulogne-Billancourt",
        "pitch": "Les finitions hautes de la gamme, au meilleur du savoir-faire français.",
        "image": "https://images.unsplash.com/photo-1666335009171-3ddc17937d6d?auto=format&fit=crop&w=1100&q=75",
        "alt": "Renault noire garée devant un bâtiment orange",
        "span": "md:col-span-7",
    },
]


def home_brands() -> list[dict]:
    """Cartes de marque : lien vers le catalogue filtré et nombre de véhicules en ligne."""
    from apps.vehicles import api as vehicles

    counts = vehicles.public_counts_by_make()
    brands = []
    for brand in HOME_BRANDS:
        slug = slugify(brand["name"])
        brands.append({**brand, "slug": slug, "count": counts.get(slug, 0)})
    return brands


def home(request: HttpRequest) -> HttpResponse:
    """Accueil (PUB-01) : recherche, véhicules mis en avant et récents, pièces populaires, promotions."""
    from apps.content import api as content
    from apps.storefront import catalogue

    context = {
        "featured": catalogue.featured_vehicles(CAROUSEL_SIZE),
        "brands": home_brands(),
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
