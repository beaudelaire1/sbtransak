"""Jeu de données de référence du lot 1, réutilisé par les tests des modules."""

from __future__ import annotations

import io
from decimal import Decimal

from PIL import Image

from apps.autodata import api as autodata
from apps.catalog import api as catalog
from apps.core.usecase import UseCaseContext


def png_bytes(color=(214, 165, 58), size=(64, 48)) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", size, color).save(out, format="PNG")
    return out.getvalue()


def reference(ctx: UseCaseContext):
    make = autodata.save_make(ctx, name="Toyota")
    model = autodata.save_model(ctx, make_id=make.pk, name="Hilux")
    conf = autodata.save_configuration(
        ctx,
        model_id=model.pk,
        data={
            "label": "2.4 D-4D 150 ch",
            "year_from": 2016,
            "year_to": 2020,
            "fuel_type": "DIESEL",
            "body_type": "PICKUP",
        },
    )
    vroot = catalog.save_category(ctx, name="Véhicules", kind="VEHICLE")
    vleaf = catalog.save_category(ctx, name="Pick-up", kind="VEHICLE", parent_id=vroot.pk)
    proot = catalog.save_category(ctx, name="Freinage", kind="PART")
    pleaf = catalog.save_category(ctx, name="Plaquettes", kind="PART", parent_id=proot.pk)
    brand = catalog.save_brand(ctx, name="Bosch")
    return {
        "make": make,
        "model": model,
        "conf": conf,
        "vroot": vroot,
        "vleaf": vleaf,
        "proot": proot,
        "pleaf": pleaf,
        "brand": brand,
    }


VEHICLE_DATA = {
    "condition": "USED",
    "vin": "JTFDE626000123456",
    "year": 2018,
    "mileage_km": 85000,
    "fuel_type": "DIESEL",
    "gearbox": "MANUAL",
    "body_type": "PICKUP",
    "power_hp": 150,
    "registration_number": "GF-123-AB",
}


def ready_vehicle(ctx: UseCaseContext, ref, *, price=Decimal("28900"), vin="JTFDE626000123456"):
    from apps.vehicles import api as vehicles

    v = vehicles.create_vehicle(
        ctx,
        title="Toyota Hilux 2.4 D-4D",
        category_id=ref["vleaf"].pk,
        list_price=price,
        data={**VEHICLE_DATA, "vin": vin, "model_id": ref["model"].pk},
    )
    catalog.add_image(ctx, product_id=v.product_id, data=png_bytes(), alt_text="Hilux vue avant")
    vehicles.add_cost_line(ctx, vehicle_id=v.pk, kind="PURCHASE", amount=Decimal("21000"))
    vehicles.mark_ready(ctx, vehicle_id=v.pk)
    return v
