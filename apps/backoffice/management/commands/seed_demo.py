"""Données de démonstration pour le développement local (jamais en production).

    python manage.py seed_demo

Crée un référentiel (constructeurs, modèles, catégories, marques), 6 véhicules et 12 pièces publiés
avec stock et photos factices, un client et une commande confirmée, ainsi qu'une
version de démonstration des CGV. Tout passe par les cas d'usage (audit, outbox, règles métier).
Idempotent : sans effet si les données existent déjà. Refusé hors DEBUG.
"""

from __future__ import annotations

import io
from decimal import Decimal

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from PIL import Image, ImageDraw

from apps.autodata import api as autodata
from apps.catalog import api as catalog
from apps.content import api as content
from apps.core.usecase import UseCaseContext
from apps.identity import api as identity
from apps.inventory import api as inventory
from apps.parties import api as parties
from apps.parts import api as parts
from apps.sales import api as sales
from apps.vehicles import api as vehicles

ACTOR_EMAIL = "seed-demo@sbtransak.local"
MARKER_SKU_TITLE = "Toyota Hilux 2.4 D-4D Double cabine"

VEHICLES = [
    # constructeur, modèle, titre, catégorie, prix, coût, année, km, carburant, boîte, carrosserie, ch, teinte
    (
        "Toyota",
        "Hilux",
        MARKER_SKU_TITLE,
        "Pick-up",
        "32900",
        "25500",
        2019,
        78000,
        "DIESEL",
        "MANUAL",
        "PICKUP",
        150,
        (52, 58, 64),
    ),
    (
        "Toyota",
        "Land Cruiser",
        "Toyota Land Cruiser 2.8 D-4D",
        "4x4 et SUV",
        "48900",
        "39800",
        2018,
        96000,
        "DIESEL",
        "AUTOMATIC",
        "SUV",
        177,
        (30, 32, 36),
    ),
    (
        "Isuzu",
        "D-Max",
        "Isuzu D-Max 1.9 Ddi Space",
        "Pick-up",
        "27500",
        "21300",
        2020,
        54000,
        "DIESEL",
        "MANUAL",
        "PICKUP",
        163,
        (120, 120, 124),
    ),
    (
        "Dacia",
        "Duster",
        "Dacia Duster 1.5 dCi 4x4",
        "4x4 et SUV",
        "16900",
        "12400",
        2019,
        61000,
        "DIESEL",
        "MANUAL",
        "SUV",
        115,
        (150, 90, 40),
    ),
    (
        "Renault",
        "Clio",
        "Renault Clio V 1.0 TCe",
        "Citadines",
        "13900",
        "10100",
        2021,
        32000,
        "PETROL",
        "MANUAL",
        "HATCHBACK",
        90,
        (160, 30, 30),
    ),
    (
        "Peugeot",
        "208",
        "Peugeot 208 1.2 PureTech Allure",
        "Citadines",
        "14900",
        "11200",
        2020,
        41000,
        "PETROL",
        "MANUAL",
        "HATCHBACK",
        100,
        (40, 70, 140),
    ),
]
PARTS = [
    # (titre, catégorie, marque, prix, coût, stock, seuil, réf. fabricant)
    ("Plaquettes de frein avant Hilux", "Plaquettes", "Bosch", "64.90", "28.00", 8, 3, "0986494522"),
    ("Plaquettes de frein avant Duster", "Plaquettes", "TRW", "42.50", "17.50", 2, 3, "GDB3332"),
    ("Disques de frein avant Hilux (paire)", "Disques", "Bosch", "139.00", "71.00", 4, 2, "0986479R73"),
    ("Disques de frein avant Clio V (paire)", "Disques", "Valeo", "89.00", "41.00", 0, 2, "197137"),
    ("Filtre à huile Hilux / Land Cruiser", "Filtres", "Mann-Filter", "14.90", "5.20", 25, 10, "W 68/3"),
    ("Filtre à air D-Max", "Filtres", "Mann-Filter", "29.90", "11.40", 6, 4, "C 27 034"),
    ("Filtre à gasoil Hilux", "Filtres", "Bosch", "34.50", "14.10", 3, 4, "F026402062"),
    (
        "Kit courroie de distribution Duster 1.5 dCi",
        "Courroies",
        "Gates",
        "189.00",
        "92.00",
        2,
        1,
        "K015578XS",
    ),
    ("Courroie d'accessoires 208 1.2", "Courroies", "Gates", "32.00", "12.80", 5, 2, "6PK1070"),
    ("Ampoule H4 12 V 60/55 W", "Éclairage", "Valeo", "9.90", "3.10", 40, 10, "032008"),
    ("Batterie 12 V 80 Ah 740 A", "Batteries", "Bosch", "169.00", "98.00", 0, 2, "0092S50080"),
    ("Balais d'essuie-glace avant (paire)", "Éclairage", "Valeo", "24.90", "9.60", 12, 4, "574369"),
]
CGV_DEMO = (
    "Texte de démonstration, à remplacer par les conditions générales de vente validées par un juriste "
    "(décision D-01).\n\nArticle 1. Objet. Ces conditions régissent les ventes de SB Transak Guyane."
)


def photo(label: str, color: tuple[int, int, int]) -> bytes:
    """Visuel factice 1200×800 aux couleurs de la charte (aucune photo sous droits)."""
    img = Image.new("RGB", (1200, 800), (7, 8, 10))
    draw = ImageDraw.Draw(img)
    for y in range(800):
        k = y / 800
        draw.line([(0, y), (1200, y)], fill=tuple(int(c * (0.35 + 0.65 * k)) for c in color))
    draw.rectangle([0, 740, 1200, 800], fill=(214, 165, 58))
    draw.text((40, 756), f"SB TRANSAK · {label} · visuel de démonstration", fill=(7, 8, 10))
    out = io.BytesIO()
    img.save(out, format="JPEG", quality=82)
    return out.getvalue()


class Command(BaseCommand):
    help = "Charge des données de démonstration (développement local uniquement)."

    def handle(self, *args, **options):
        if not settings.DEBUG:
            raise CommandError("seed_demo est réservé au développement local (DEBUG=True).")
        if self._already_loaded():
            self.stdout.write("Données de démonstration déjà présentes : rien à faire.")
            return
        ctx = UseCaseContext(actor=self._actor(), request_id="seed-demo")
        ref = self._reference(ctx)
        self._vehicles(ctx, ref)
        part_ids = self._parts(ctx, ref)
        self._legal(ctx)
        self._sales(ctx, part_ids)
        self.stdout.write(
            self.style.SUCCESS(
                "Démonstration chargée : 6 véhicules, 12 pièces, un client et une commande confirmée. "
                "Créez votre compte de gestion avec : python manage.py create_staff <e-mail> "
                "--role SUPER_ADMIN --role DIRECTION --ref DIR-001"
            )
        )

    @staticmethod
    def _already_loaded() -> bool:
        return bool(catalog.staff_products(query=MARKER_SKU_TITLE, kind="VEHICLE", limit=1))

    @staticmethod
    def _actor():
        return identity.ensure_system_actor(
            ACTOR_EMAIL, roles=["DIRECTION", "SUPER_ADMIN"], reference="SEED-DEMO"
        )

    def _reference(self, ctx) -> dict:
        """Référentiel : réutilise ce qui existe déjà (même nom), crée le reste. Renvoie des identifiants."""
        ref: dict = {"models": {}, "categories": {}, "brands": {}}
        makes = {m.name.lower(): m.id for m in autodata.makes()}
        for make_name, model_name, *_ in VEHICLES:
            if make_name.lower() not in makes:
                makes[make_name.lower()] = autodata.save_make(ctx, name=make_name).pk
            make_id = makes[make_name.lower()]
            existing = {m.name.lower(): m.id for m in autodata.models_for(make_id)}
            ref["models"][model_name] = existing.get(model_name.lower()) or (
                autodata.save_model(ctx, make_id=make_id, name=model_name).pk
            )

        def category(name, kind, parent_id=None):
            for c in catalog.categories(kind):
                if c.name.lower() == name.lower() and c.parent_id == parent_id:
                    return c.id
            return catalog.save_category(ctx, name=name, kind=kind, parent_id=parent_id).pk

        vroot = category("Véhicules", "VEHICLE")
        for name in ("Pick-up", "4x4 et SUV", "Citadines"):
            ref["categories"][name] = category(name, "VEHICLE", vroot)
        tree = {
            "Freinage": ["Plaquettes", "Disques"],
            "Filtration": ["Filtres"],
            "Moteur": ["Courroies"],
            "Électricité": ["Éclairage", "Batteries"],
        }
        for root, leaves in tree.items():
            parent = category(root, "PART")
            for leaf in leaves:
                ref["categories"][leaf] = category(leaf, "PART", parent)
        brands = {b.name.lower(): b.id for b in catalog.brands()}
        for brand in ("Bosch", "Valeo", "Mann-Filter", "Gates", "TRW"):
            ref["brands"][brand] = brands.get(brand.lower()) or catalog.save_brand(ctx, name=brand).pk
        return ref

    def _vehicles(self, ctx, ref) -> None:
        for i, row in enumerate(VEHICLES):
            _, model_name, title, cat, price, cost, year, km, fuel, gearbox, body, hp, color = row
            v = vehicles.create_vehicle(
                ctx,
                title=title,
                category_id=ref["categories"][cat],
                list_price=Decimal(price),
                description=f"{title}, {year}, {km:,} km. Véhicule de démonstration.".replace(",", " "),
                data={
                    "condition": "USED",
                    "vin": f"VF1SBTDEMA0000{i:03d}",
                    "year": year,
                    "mileage_km": km,
                    "fuel_type": fuel,
                    "gearbox": gearbox,
                    "body_type": body,
                    "power_hp": hp,
                    "registration_number": f"GF-{100 + i}-SB",
                    "model_id": ref["models"][model_name],
                },
            )
            catalog.add_image(ctx, product_id=v.product_id, data=photo(title, color), alt_text=title)
            vehicles.add_cost_line(ctx, vehicle_id=v.pk, kind="PURCHASE", amount=Decimal(cost))
            vehicles.mark_ready(ctx, vehicle_id=v.pk)
            inventory.adjust_stock(
                ctx,
                product_id=v.product_id,
                tracking="SERIAL",
                delta=1,
                reason="INITIAL",
                comment="Démonstration",
                unit_cost=Decimal(cost),
            )
            catalog.publish_product(ctx, product_id=v.product_id)

    def _parts(self, ctx, ref) -> dict[str, object]:
        ids = {}
        for title, cat, brand, price, cost, stock, minimum, mref in PARTS:
            p = parts.create_part(
                ctx,
                title=title,
                category_id=ref["categories"][cat],
                list_price=Decimal(price),
                description=f"{title}. Pièce neuve {brand}, article de démonstration.",
                data={"brand_id": ref["brands"][brand], "condition": "NEW"},
                references=[("MANUFACTURER", mref)],
            )
            if stock:
                inventory.adjust_stock(
                    ctx,
                    product_id=p.product_id,
                    tracking="BULK",
                    delta=stock,
                    reason="INITIAL",
                    comment="Démonstration",
                    unit_cost=Decimal(cost),
                )
            inventory.set_minimum(ctx, product_id=p.product_id, tracking="BULK", minimum_quantity=minimum)
            catalog.add_image(ctx, product_id=p.product_id, data=photo(title, (90, 90, 96)), alt_text=title)
            catalog.publish_product(ctx, product_id=p.product_id)
            ids[title] = p.product_id
        return ids

    @staticmethod
    def _legal(ctx) -> None:
        if content.current_legal("CGV") is None:
            content.save_legal_draft(ctx, kind="CGV", body=CGV_DEMO, change_summary="Démonstration")
            content.publish_legal_draft(ctx, kind="CGV")

    @staticmethod
    def _sales(ctx, part_ids) -> None:
        customer = parties.save_customer(
            ctx, kind="PERSON", first_name="Léa", last_name="Martin", email="lea.martin@example.test"
        )
        order = sales.create_order(ctx, customer_id=customer.pk)
        for title, quantity in (
            ("Filtre à huile Hilux / Land Cruiser", 2),
            ("Plaquettes de frein avant Hilux", 1),
        ):
            sales.set_order_line(ctx, order_id=order.pk, product_id=part_ids[title], quantity=quantity)
        sales.confirm_order(ctx, order_id=order.pk)
