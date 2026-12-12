"""Ligne figée à partir de la fiche produit (SAL-02, BR-02, BR-05, BR-06, D-11)."""

from __future__ import annotations

from decimal import Decimal
from uuid import UUID

from django.core.exceptions import PermissionDenied

from apps.catalog import api as catalog
from apps.core import api as core
from apps.core.errors import BusinessRuleViolation
from apps.core.usecase import UseCaseContext
from apps.inventory import api as inventory
from apps.sales.domain import pricing, tax
from apps.vehicles import api as vehicles


def tax_parameters() -> dict:
    """Taux de TVA réglés par la direction (Paramètres › TVA), sans attendre de décision D-11."""
    return core.tax_parameters()


def unit_cost(product_id: UUID, kind: str) -> Decimal:
    """Coût de revient courant : somme des coûts d'un véhicule (VEH-05), PMP d'une pièce."""
    if kind == "VEHICLE":
        return vehicles.cost_price(product_id)
    a = inventory.availability_for([product_id]).get(product_id)
    return a.average_cost if a else Decimal("0")


def priced_line(
    ctx: UseCaseContext,
    *,
    product_id: UUID,
    quantity: int,
    unit_price: Decimal | None = None,
    discount_kind: str = "",
    discount_value: Decimal = Decimal("0"),
    catalog_price: bool = False,
) -> dict:
    """Champs d'une ligne prête à enregistrer, contrôles de remise et de coût compris.

    `catalog_price=True` (commande en ligne) : prix publié, sans remise. Les dérogations ont été
    décidées par la gestion au moment de fixer le prix ou la promotion ; le client n'en porte aucune.
    """
    if catalog_price:
        unit_price, discount_kind, discount_value = None, "", Decimal("0")
    product = catalog.get_product(product_id)
    if product.status == "ARCHIVED":
        raise BusinessRuleViolation("archived", f"« {product.title} » est archivé.", field="sku")
    if product.kind == "VEHICLE":
        if quantity != 1:
            raise BusinessRuleViolation(
                "vehicle_qty", "Une ligne de véhicule a une quantité de 1 (BR-10).", field="quantity"
            )
        if vehicles.lifecycle_of([product_id]).get(product_id) != "READY":
            raise BusinessRuleViolation(
                "vehicle_not_ready", f"« {product.title} » n'est pas prêt à la vente (BR-13).", field="sku"
            )
    effective = product.price.effective_price
    price = effective if unit_price is None else unit_price
    rate = tax.rate_for(product.tax_category, tax_parameters())
    amounts = pricing.compute_line(quantity, price, discount_kind, discount_value or Decimal("0"), rate)
    base = effective * quantity
    reduction = (base - amounts.net) * 100 / base if base > 0 else Decimal("0")
    limit = core.sales_settings().max_discount_percent
    if reduction > limit and not catalog_price and not ctx.has_perm("sales.discount_above_limit"):
        raise PermissionDenied(
            f"Remise de {reduction:.1f} % au-delà du plafond de {limit} % : dérogation requise (BR-05)."
        )
    cost = unit_cost(product_id, product.kind)
    below_cost = bool(cost) and amounts.net < (cost * quantity).quantize(Decimal("0.01"))
    if below_cost and not catalog_price and not ctx.has_perm("sales.sell_below_cost"):
        raise PermissionDenied("Prix sous le coût de revient : dérogation requise (BR-06).")
    origin = {
        "list_price": str(product.list_price),
        "effective_price": str(effective),
        "promotion": product.price.promotion.name if product.price.promotion else "",
        "manual_price": unit_price is not None and unit_price != effective,
        "below_cost": below_cost,
        "discount_percent": f"{reduction:.2f}",
    }
    if (below_cost or reduction > limit) and not catalog_price:
        ctx.audit(("catalog.Product", str(product_id)), derogation=origin)
    return {
        "product_id": product_id,
        "kind_snapshot": product.kind,
        "description_snapshot": product.title[:300],
        "sku_snapshot": product.sku,
        "quantity": quantity,
        "unit_price": price,
        "discount_kind": discount_kind if amounts.discount else "",
        "discount_value": discount_value if amounts.discount else Decimal("0"),
        "discount_amount": amounts.discount,
        "tax_rate": rate,
        "line_net": amounts.net,
        "line_tax": amounts.tax,
        "line_total": amounts.total,
        "price_origin": origin,
    }


def document_totals(lines) -> dict:
    t = pricing.totals(
        pricing.LineAmounts(
            gross=(line.unit_price * line.quantity).quantize(Decimal("0.01")),
            discount=line.discount_amount,
            net=line.line_net,
            tax=line.line_tax,
            total=line.line_total,
        )
        for line in lines
    )
    return {"subtotal": t.subtotal, "discount_total": t.discount, "tax_total": t.tax, "total": t.total}
