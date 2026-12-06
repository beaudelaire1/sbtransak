"""Favoris de l'espace client (ACC-04). Un favori ne porte que sur un produit publié."""

from __future__ import annotations

from uuid import UUID

from django.core.exceptions import PermissionDenied

from apps.catalog.domain.states import PublicationStatus
from apps.catalog.models import Favorite, Product
from apps.core.errors import BusinessRuleViolation
from apps.core.usecase import UseCaseContext, use_case

MAX_FAVORITES = 200


def _user(ctx: UseCaseContext):
    if ctx.actor is None or not ctx.actor.is_authenticated:
        raise PermissionDenied("favorites")
    return ctx.actor


@use_case(public=True)
def add_favorite(ctx: UseCaseContext, *, product_id: UUID) -> bool:
    user = _user(ctx)
    if not Product.objects.filter(pk=product_id, status=PublicationStatus.PUBLISHED).exists():
        raise BusinessRuleViolation("not_public", "Ce produit n'est plus en ligne.")
    if Favorite.objects.filter(user=user).count() >= MAX_FAVORITES:
        raise BusinessRuleViolation("favorites_full", f"{MAX_FAVORITES} favoris au plus.")
    _, created = Favorite.objects.get_or_create(user=user, product_id=product_id)
    return created


@use_case(public=True)
def remove_favorite(ctx: UseCaseContext, *, product_id: UUID) -> bool:
    deleted, _ = Favorite.objects.filter(user=_user(ctx), product_id=product_id).delete()
    return bool(deleted)
