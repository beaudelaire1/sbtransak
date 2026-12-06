from django.apps import AppConfig


class BillingConfig(AppConfig):
    name = "apps.billing"
    label = "billing"
    verbose_name = "Facturation"

    def ready(self) -> None:
        from apps.core.events import autodiscover_handlers

        autodiscover_handlers(self)

        from apps.billing.api import sales_provider
        from apps.sales.api import register_billing_provider

        register_billing_provider(sales_provider)
