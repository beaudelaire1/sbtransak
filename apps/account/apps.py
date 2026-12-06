from django.apps import AppConfig


class AccountConfig(AppConfig):
    name = "apps.account"
    label = "customer_account"  # « account » est pris par allauth.account
    verbose_name = "Espace client"

    def ready(self) -> None:
        from apps.core.events import autodiscover_handlers

        autodiscover_handlers(self)
