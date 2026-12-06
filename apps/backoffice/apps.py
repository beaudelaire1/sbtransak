from django.apps import AppConfig


class BackofficeConfig(AppConfig):
    name = "apps.backoffice"
    label = "backoffice"
    verbose_name = "Gestion"

    def ready(self) -> None:
        from apps.backoffice.composition import record_received_goods
        from apps.core.events import autodiscover_handlers
        from apps.inventory import api as inventory
        from apps.procurement import api as procurement
        from apps.vehicles import api as vehicles

        # Composition : le cycle d'un véhicule (couche 2) consulte les allocations (couche 3)
        # sans dépendre d'`inventory` (ARCHITECTURE §4.2, inversion de dépendance).
        vehicles.register_allocation_check(inventory.has_active_allocation)
        # Achats (couche 3) → registre (couche 3) : inscription des biens d'occasion reçus (REG-01).
        procurement.register_used_goods_recorder(record_received_goods)
        autodiscover_handlers(self)
