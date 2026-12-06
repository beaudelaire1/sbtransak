from django.apps import AppConfig


class VehiclesConfig(AppConfig):
    name = "apps.vehicles"
    label = "vehicles"
    verbose_name = "Véhicules"

    def ready(self) -> None:
        from apps.catalog import api as catalog
        from apps.core.events import autodiscover_handlers

        def vehicle_publishable(product_id) -> list[str]:
            from apps.vehicles.domain.states import Lifecycle
            from apps.vehicles.models import Vehicle

            status = Vehicle.objects.filter(product_id=product_id).values_list("status", flat=True).first()
            if status != Lifecycle.READY:
                return ["Le véhicule doit être « prêt à la vente » avant publication."]
            return []

        catalog.register_publish_guard("VEHICLE", vehicle_publishable)
        autodiscover_handlers(self)
