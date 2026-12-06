from django.apps import AppConfig


class InventoryConfig(AppConfig):
    name = "apps.inventory"
    label = "inventory"
    verbose_name = "Stock"

    def ready(self) -> None:
        from apps.catalog import api as catalog
        from apps.core.events import autodiscover_handlers

        def archive_guard(product_id) -> list[str]:
            from apps.inventory.api import archive_problems

            return archive_problems(product_id)

        catalog.register_archive_guard(archive_guard)
        autodiscover_handlers(self)
