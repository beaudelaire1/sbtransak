from django.apps import AppConfig


class PartsConfig(AppConfig):
    name = "apps.parts"
    label = "parts"
    verbose_name = "Pièces détachées"

    def ready(self) -> None:
        from apps.catalog import api as catalog
        from apps.core.events import autodiscover_handlers

        def part_publishable(product_id) -> list[str]:
            from apps.parts.models import Part

            part = Part.objects.filter(product_id=product_id).first()
            if part is None:
                return ["Fiche pièce introuvable."]
            problems = []
            if part.brand_id is None:
                problems.append("La marque est obligatoire.")
            if not part.condition:
                problems.append("L'état est obligatoire.")
            return problems

        catalog.register_publish_guard("PART", part_publishable)
        autodiscover_handlers(self)
