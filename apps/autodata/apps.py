from django.apps import AppConfig


class AutodataConfig(AppConfig):
    name = "apps.autodata"
    label = "autodata"
    verbose_name = "Référentiel automobile"

    def ready(self) -> None:
        from apps.core.events import autodiscover_handlers

        autodiscover_handlers(self)
