from django.urls import path

from apps.account.web import account, customer

app_name = "account"
urlpatterns = [
    path("", customer.home, name="home"),
    path("profil/", customer.profile, name="profile"),
    path("adresses/", customer.addresses, name="addresses"),
    path("adresses/<uuid:address_id>/", customer.addresses, name="address_edit"),
    path("adresses/<uuid:address_id>/supprimer/", customer.address_remove, name="address_remove"),
    path("securite/", account.security, name="security"),
    path("favoris/", customer.favorites, name="favorites"),
    path("favoris/modifier/", customer.favorites, name="favorite"),
    path("demandes/", customer.requests_page, name="requests"),
    path("devis/", customer.quote_list, name="quotes"),
    path("devis/<str:number>/", customer.quote_detail, name="quote"),
    path("devis/<str:number>/v<int:version_no>.pdf", customer.quote_pdf, name="quote_pdf"),
    path("commandes/", customer.order_list, name="orders"),
    path("commandes/<str:number>/", customer.order_detail, name="order"),
    path("commandes/<str:number>/annuler/", customer.order_cancel, name="order_cancel"),
    path("commandes/<str:number>/retractation/", customer.withdrawal, name="withdrawal"),
    path("factures/", customer.invoice_list, name="invoices"),
    path("factures/<str:number>.pdf", customer.invoice_pdf, name="invoice_pdf"),
    path("notifications/", account.notifications_page, name="notifications"),
    path("notifications/tout-lire/", account.notifications_read_all, name="notifications_read_all"),
    path("donnees/", customer.personal_data, name="data"),
]
