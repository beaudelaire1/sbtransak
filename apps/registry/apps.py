from django.apps import AppConfig


class RegistryConfig(AppConfig):
    name = "apps.registry"
    label = "registry"
    verbose_name = "Registre"

    def ready(self) -> None:
        from apps.core.events import autodiscover_handlers

        autodiscover_handlers(self)
