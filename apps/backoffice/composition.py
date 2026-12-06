"""Composition des modules d'une même couche (ARCHITECTURE §4.2, inversion de dépendance).

Branché au démarrage par `BackofficeConfig.ready()`.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from uuid import UUID

from apps.catalog import api as catalog
from apps.core.usecase import UseCaseContext
from apps.parts import api as parts
from apps.registry import api as registry
from apps.vehicles import api as vehicles

SECOND_HAND = {"USED", "REFURBISHED"}


def record_received_goods(
    ctx: UseCaseContext,
    *,
    product_id: UUID,
    identification: str,
    seller_id: UUID,
    identity: dict,
    price: Decimal,
    landed: Decimal,
    payment_method: str,
    source: str,
    source_reference: str,
    acquired_at: date,
) -> UUID | None:
    """Pour chaque ligne reçue : coût d'achat du véhicule, puis inscription au registre si le bien
    est d'occasion (REG-01, BR-60), dans la transaction de la réception."""
    product = catalog.get_product(product_id)
    if product.kind == "VEHICLE":
        detail = vehicles.detail_by_product(product_id)
        condition = detail.card.condition if detail else "USED"
        vehicles.record_purchase_cost(
            ctx, product_id=product_id, amount=price, landed=landed, reference=source_reference
        )
        if not identification.strip() and detail:
            staff = vehicles.staff_view(detail.card.id, with_costs=False)
            identification = staff.vin or staff.registration_number
        description = product.title
    else:
        detail = parts.detail_by_product(product_id)
        condition = detail.card.condition if detail else "NEW"
        description = product.title
    if condition not in SECOND_HAND:
        return None
    entry = registry.record_entry(
        ctx,
        product_id=product_id,
        description=f"{description} ({product.sku})",
        identification=identification or product.sku,
        seller_id=seller_id,
        identity=registry.SellerIdentity(**identity),
        price=price,
        payment_method=payment_method,
        source=source,
        source_reference=source_reference,
        acquired_at=acquired_at,
    )
    return entry.pk
