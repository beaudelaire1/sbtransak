from django.apps import AppConfig


class EInvoicingConfig(AppConfig):
    name = "apps.einvoicing"
    label = "einvoicing"
    verbose_name = "Facturation électronique"

    def ready(self) -> None:
        from apps.core.events import autodiscover_handlers

        autodiscover_handlers(self)
