"""Publication, dépublication, archivage (SPEC §7.1)."""

from __future__ import annotations

from uuid import UUID

from django.core.exceptions import PermissionDenied

from apps.catalog.domain.states import PublicationStatus
from apps.catalog.events import ProductPublished, ProductUnpublished
from apps.catalog.models import Product
from apps.core import time
from apps.core.usecase import UseCaseContext, use_case


@use_case(permission="catalog.publish_product", audit="catalog.product.publish")
def publish_product(ctx: UseCaseContext, *, product_id: UUID) -> Product:
    product = Product.objects.select_for_update().get(pk=product_id)
    product.published_at = time.now()
    product.save(update_fields=["published_at", "updated_at"])
    product.transition_to(PublicationStatus.PUBLISHED, ctx=ctx)
    ctx.audit(product, status="PUBLISHED")
    ctx.emit(ProductPublished(product_id=product.pk, kind=product.kind))
    return product


def unpublish(ctx: UseCaseContext, product: Product | UUID, *, reason: str) -> None:
    """Dépublication par un collaborateur autorisé ou par le système (véhicule vendu, retiré).
    À appeler dans la transaction d'un cas d'usage."""
    if not isinstance(product, Product):
        product = Product.objects.select_for_update().get(pk=product)
    if ctx.actor is not None and not ctx.has_perm("catalog.publish_product"):
        raise PermissionDenied("catalog.publish_product")
    if product.status != PublicationStatus.PUBLISHED:
        return
    product.transition_to(PublicationStatus.UNPUBLISHED, ctx=ctx, reason=reason)
    ctx.emit(ProductUnpublished(product_id=product.pk, kind=product.kind, reason=reason))


@use_case(permission="catalog.publish_product", audit="catalog.product.unpublish")
def unpublish_product(ctx: UseCaseContext, *, product_id: UUID, reason: str = "") -> Product:
    product = Product.objects.select_for_update().get(pk=product_id)
    unpublish(ctx, product, reason=reason or "Dépublié par un collaborateur")
    ctx.audit(product, status="UNPUBLISHED", reason=reason)
    return product


@use_case(permission="catalog.archive_product", audit="catalog.product.archive")
def archive_product(ctx: UseCaseContext, *, product_id: UUID, reason: str = "") -> Product:
    product = Product.objects.select_for_update().get(pk=product_id)
    product.transition_to(PublicationStatus.ARCHIVED, ctx=ctx, reason=reason)
    product.archived_at = time.now()
    product.save(update_fields=["archived_at", "updated_at"])
    ctx.audit(product, status="ARCHIVED", reason=reason)
    return product
