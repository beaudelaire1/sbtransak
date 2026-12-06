from django.apps import AppConfig


class ContentConfig(AppConfig):
    name = "apps.content"
    label = "content"
    verbose_name = "Contenus"

    def ready(self) -> None:
        from apps.core.events import autodiscover_handlers

        autodiscover_handlers(self)
