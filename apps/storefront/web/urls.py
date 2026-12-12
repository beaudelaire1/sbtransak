from django.urls import path

from apps.storefront.web import cart, catalogue, einvoicing_webhooks, pages, payment, public

app_name = "storefront"
urlpatterns = [
    path("", public.home, name="home"),
    path("contact/", public.contact, name="contact"),
    path("vehicules/", catalogue.vehicle_list, name="vehicles"),
    path("vehicules/<slug:slug>/", catalogue.vehicle_detail, name="vehicle_detail"),
    path("pieces/", catalogue.part_list, name="parts"),
    path("pieces/selecteur/", catalogue.vehicle_selector, name="vehicle_selector"),
    path("pieces/<slug:slug>/", catalogue.part_detail, name="part_detail"),
    path("promotions/", catalogue.promotions, name="promotions"),
    path("recherche/", catalogue.search, name="search"),
    path("demande/", catalogue.inquiry, name="inquiry"),
    path("panier/", cart.cart_page, name="cart"),
    path("panier/ajouter/", cart.cart_add, name="cart_add"),
    path("panier/modifier/", cart.cart_update, name="cart_update"),
    path("commande/", cart.checkout, name="checkout"),
    path("a-propos/", pages.about, name="about"),
    path("faq/", pages.faq, name="faq"),
    path("mentions-legales/", pages.legal_page("LEGAL_NOTICE"), name="legal_notice"),
    path("confidentialite/", pages.legal_page("PRIVACY"), name="privacy"),
    path("cgv/", pages.legal_page("CGV"), name="cgv"),
    path("cookies/", pages.legal_page("COOKIES"), name="cookies"),
    path("paiement/<str:token>/", payment.pay, name="payment"),
    path("paiement/<str:token>/merci/", payment.pay_return, {"outcome": "success"}, name="payment_success"),
    path("paiement/<str:token>/annule/", payment.pay_return, {"outcome": "cancel"}, name="payment_cancel"),
    path("webhooks/stripe/", payment.stripe_webhook, name="stripe_webhook"),
    path("webhooks/facturation/<slug:provider>/", einvoicing_webhooks.pdp_webhook, name="einvoicing_webhook"),
    path("sitemap.xml", pages.sitemap, name="sitemap"),
    path("robots.txt", pages.robots, name="robots"),
]
