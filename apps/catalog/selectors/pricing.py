"""Prix effectif en SQL (`annotate_prices`), même règle que `domain.pricing.compute` (ARCHITECTURE §5.6)."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from django.db.models import Case, CharField, DecimalField, F, OuterRef, Q, QuerySet, Subquery, Value, When
from django.db.models.functions import Coalesce, Least, Round, StrIndex

from apps.catalog.domain.pricing import PromotionRule, compute
from apps.catalog.models import Category, Promotion, PromotionTarget
from apps.core import time

MONEY = DecimalField(max_digits=12, decimal_places=2)


def _active(at: datetime) -> Q:
    return Q(promotion__is_active=True, promotion__starts_at__lte=at, promotion__ends_at__gt=at)


def best_discount(
    product_ref: str = "pk", price_ref: str = "list_price", path_ref: str = "category__path", at=None
):
    """Sous-requête : meilleure remise active pour le produit référencé par OuterRef.

    Une cible de catégorie s'applique si `path` de la catégorie ciblée est un préfixe de celui
    de la catégorie du produit (catégorie ou descendante).
    """
    at = at or time.now()
    price = OuterRef(price_ref)
    discount = Case(
        When(
            promotion__kind=Promotion.Kind.PERCENT,
            then=Round(price * F("promotion__value") / Value(Decimal(100)), 2),
        ),
        default=Least(F("promotion__value"), price),
        output_field=MONEY,
    )
    return (
        PromotionTarget.objects.filter(_active(at))
        .annotate(
            prefix_pos=StrIndex(
                Coalesce(OuterRef(path_ref), Value(""), output_field=CharField()), F("category__path")
            )
        )
        .filter(Q(product_id=OuterRef(product_ref)) | Q(category__isnull=False, prefix_pos=1))
        .annotate(d=discount)
        .order_by("-d")
        .values("d")[:1]
    )


def annotate_prices(qs: QuerySet, *, at: datetime | None = None) -> QuerySet:
    """Ajoute `discount` et `effective_price` à un queryset de `Product`."""
    sub = Subquery(best_discount(at=at), output_field=MONEY)
    return qs.annotate(discount=Coalesce(sub, Value(Decimal("0.00")), output_field=MONEY)).annotate(
        effective_price=F("list_price") - F("discount")
    )


def rules_for(product, at: datetime | None = None) -> list[PromotionRule]:
    """Promotions applicables à un produit, pour `compute()` en Python."""
    at = at or time.now()
    category_ids: list = []
    if product.category_id:
        path = Category.objects.values_list("path", flat=True).get(pk=product.category_id)
        prefixes = {path[: i + 1] for i, ch in enumerate(path) if ch == "/" and i > 0}
        category_ids = list(Category.objects.filter(path__in=prefixes).values_list("pk", flat=True))
    targets = (
        PromotionTarget.objects.filter(_active(at))
        .filter(Q(product_id=product.pk) | Q(category_id__in=category_ids))
        .select_related("promotion")
        .order_by("promotion__starts_at")
    )
    seen, rules = set(), []
    for t in targets:
        if t.promotion_id not in seen:
            seen.add(t.promotion_id)
            p = t.promotion
            rules.append(PromotionRule(id=p.pk, name=p.name, kind=p.kind, value=p.value))
    return rules


def price_of(product, at: datetime | None = None):
    return compute(product.list_price, rules_for(product, at))
