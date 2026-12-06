"""Photos d'un produit (CAT-04, ARCHITECTURE §5.12)."""

from __future__ import annotations

from uuid import UUID

from django.db.models import Max

from apps.catalog.models import Product, ProductImage
from apps.core.errors import BusinessRuleViolation
from apps.core.files import clean_upload, store_file
from apps.core.usecase import UseCaseContext, use_case

IMAGE_TYPES = {"image/jpeg", "image/png", "image/webp"}
MAX_IMAGES = 30


@use_case(permission="catalog.change_product", audit="catalog.image.add")
def add_image(
    ctx: UseCaseContext, *, product_id: UUID, data: bytes, alt_text: str, original_name: str = ""
) -> ProductImage:
    product = Product.objects.select_for_update().get(pk=product_id)
    if not alt_text.strip():
        raise BusinessRuleViolation("alt_required", "Décrivez la photo (texte alternatif).", field="alt_text")
    if product.images.count() >= MAX_IMAGES:
        raise BusinessRuleViolation("too_many_images", f"{MAX_IMAGES} photos au plus par produit.")
    clean = clean_upload(data, allowed=IMAGE_TYPES)
    stored = store_file(
        clean, bucket="public", owner_module="catalog", original_name=original_name, prefix=str(product.pk)
    )
    position = (product.images.aggregate(m=Max("position"))["m"] or 0) + 1 if product.images.exists() else 0
    image = ProductImage.objects.create(
        product=product, file=stored, alt_text=alt_text.strip()[:200], position=position
    )
    ctx.audit(product, image_added=str(image.pk))
    from django.db import transaction

    from apps.catalog.tasks import build_image_variants

    transaction.on_commit(lambda: build_image_variants.enqueue(str(image.pk)))
    return image


@use_case(permission="catalog.change_product", audit="catalog.image.update")
def update_image(ctx: UseCaseContext, *, image_id: UUID, alt_text: str) -> None:
    if not alt_text.strip():
        raise BusinessRuleViolation("alt_required", "Décrivez la photo (texte alternatif).", field="alt_text")
    image = ProductImage.objects.select_for_update().get(pk=image_id)
    image.alt_text = alt_text.strip()[:200]
    image.save(update_fields=["alt_text", "updated_at"])
    ctx.audit(image.product, image_updated=str(image.pk))


@use_case(permission="catalog.change_product", audit="catalog.image.reorder")
def reorder_images(ctx: UseCaseContext, *, product_id: UUID, ordered_ids: list[UUID]) -> None:
    """La première photo devient la principale."""
    product = Product.objects.select_for_update().get(pk=product_id)
    images = {img.pk: img for img in product.images.all()}
    if set(ordered_ids) != set(images):
        raise BusinessRuleViolation("reorder", "La liste des photos ne correspond pas.")
    for position, image_id in enumerate(ordered_ids):
        ProductImage.objects.filter(pk=image_id).update(position=position)
    ctx.audit(product, images_order=[str(i) for i in ordered_ids])


@use_case(permission="catalog.change_product", audit="catalog.image.remove")
def remove_image(ctx: UseCaseContext, *, image_id: UUID) -> None:
    image = ProductImage.objects.select_related("product").get(pk=image_id)
    product = Product.objects.select_for_update().get(pk=image.product_id)
    if product.status == "PUBLISHED" and product.images.count() == 1:
        raise BusinessRuleViolation("last_image", "Un produit publié garde au moins une photo.")
    image.delete()  # le fichier reste stocké (StoredFile) : historique et purge planifiée
    for position, img in enumerate(product.images.order_by("position")):
        if img.position != position:
            ProductImage.objects.filter(pk=img.pk).update(position=position)
    ctx.audit(product, image_removed=str(image_id))
