"""Routes du module `einvoicing`. Les notifications des plateformes sont reçues par storefront
(comme celles de Stripe), qui appelle `einvoicing.api.receive_pdp_webhook`."""

public_urlpatterns: list = []
account_urlpatterns: list = []
gestion_urlpatterns: list = []
