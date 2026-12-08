"""Pages éditoriales, pages légales versionnées et référencement (PUB-09, PUB-10)."""

from __future__ import annotations

from django.conf import settings
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import render
from django.urls import reverse
from django.views.decorators.cache import cache_page
from django.views.decorators.http import require_GET

from apps.catalog import api as catalog
from apps.content import api as content

LEGAL_ROUTES = {
    "LEGAL_NOTICE": "storefront:legal_notice",
    "PRIVACY": "storefront:privacy",
    "CGV": "storefront:cgv",
    "COOKIES": "storefront:cookies",
}


@require_GET
def about(request: HttpRequest) -> HttpResponse:
    return render(request, "storefront/about.html")


@require_GET
def faq(request: HttpRequest) -> HttpResponse:
    return render(request, "storefront/faq.html", {"groups": content.faq_by_theme()})


def legal_page(kind: str):
    @require_GET
    def view(request: HttpRequest) -> HttpResponse:
        version = content.current_legal(kind)
        requested = request.GET.get("version")
        if requested:  # consultation d'une version antérieure publiée
            match = next(
                (
                    v
                    for v in content.legal_versions(kind)
                    if str(v.version_no) == requested and v.published_at
                ),
                None,
            )
            if match is None:
                raise Http404
            version = match
        history = [v for v in content.legal_versions(kind) if v.published_at]
        return render(
            request,
            "storefront/legal.html",
            {
                "version": version,
                "history": history,
                "title": dict(content.LegalKind.choices)[kind],
                "kind": kind,
            },
        )

    view.__name__ = f"legal_{kind.lower()}"
    return view


@require_GET
@cache_page(60 * 15)
def sitemap(request: HttpRequest) -> HttpResponse:
    base = settings.SITE_URL.rstrip("/")
    static_routes = [
        "storefront:home",
        "storefront:vehicles",
        "storefront:parts",
        "storefront:promotions",
        "storefront:about",
        "storefront:faq",
        "storefront:contact",
        *LEGAL_ROUTES.values(),
    ]
    urls = [(base + reverse(name), None) for name in static_routes]
    for product in catalog.public_products_for_sitemap():
        route = "storefront:vehicle_detail" if product.kind == "VEHICLE" else "storefront:part_detail"
        urls.append((base + reverse(route, kwargs={"slug": product.slug}), product.updated_at))
    return render(request, "storefront/sitemap.xml", {"urls": urls}, content_type="application/xml")


@require_GET
def robots(request: HttpRequest) -> HttpResponse:
    base = settings.SITE_URL.rstrip("/")
    lines = [
        "User-agent: *",
        "Disallow: /gestion/",
        "Disallow: /compte/",
        "Disallow: /panier/",
        "Disallow: /commande/",
        "Disallow: /recherche/",
        "Disallow: /demande/",
        "Disallow: /paiement/",
        "Disallow: /webhooks/",
        # Jamais le chemin de l'admin Django (DJANGO_ADMIN_URL) : robots.txt est public, le publier
        # annulerait l'intérêt d'un chemin non devinable.
        f"Sitemap: {base}/sitemap.xml",
        "",
    ]
    return HttpResponse("\n".join(lines), content_type="text/plain; charset=utf-8")
