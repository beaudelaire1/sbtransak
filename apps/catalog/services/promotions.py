"""Promotions (CAT-07)."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from uuid import UUID

from apps.catalog.models import Promotion, PromotionTarget
from apps.core.errors import BusinessRuleViolation
from apps.core.usecase import UseCaseContext, use_case


@use_case(permission="catalog.manage_prices", audit="catalog.promotion.save")
def save_promotion(
    ctx: UseCaseContext,
    *,
    promotion_id: UUID | None = None,
    name: str,
    kind: str,
    value: Decimal,
    starts_at: datetime,
    ends_at: datetime,
    is_active: bool,
    product_ids: list[UUID],
    category_ids: list[UUID],
) -> Promotion:
    if ends_at <= starts_at:
        raise BusinessRuleViolation("dates", "La fin doit suivre le début.", field="ends_at")
    if value <= 0 or (kind == Promotion.Kind.PERCENT and value > 100):
        raise BusinessRuleViolation("value", "Valeur de remise invalide.", field="value")
    if not product_ids and not category_ids:
        raise BusinessRuleViolation("targets", "Choisissez au moins un produit ou une catégorie.")
    values = {
        "name": name.strip(),
        "kind": kind,
        "value": value,
        "starts_at": starts_at,
        "ends_at": ends_at,
        "is_active": is_active,
    }
    if promotion_id:
        promo = Promotion.objects.select_for_update().get(pk=promotion_id)
        for k, v in values.items():
            setattr(promo, k, v)
        promo.save()
        promo.targets.all().delete()
    else:
        promo = Promotion.objects.create(**values)
    PromotionTarget.objects.bulk_create(
        [PromotionTarget(promotion=promo, product_id=p) for p in dict.fromkeys(product_ids)]
        + [PromotionTarget(promotion=promo, category_id=c) for c in dict.fromkeys(category_ids)]
    )
    ctx.audit(
        promo,
        **{k: str(v) for k, v in values.items()},
        products=len(product_ids),
        categories=len(category_ids),
    )
    return promo
