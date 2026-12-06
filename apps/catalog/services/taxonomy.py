"""Catégories et marques (CAT-03)."""

from __future__ import annotations

from uuid import UUID

from django.utils.text import slugify

from apps.catalog.models import Brand, Category
from apps.core.errors import BusinessRuleViolation
from apps.core.usecase import UseCaseContext, use_case


def _rebuild_paths(category: Category) -> None:
    """Recalcule `path` de la catégorie et de ses descendants."""
    parent_path = category.parent.path if category.parent_id else "/"
    category.path = f"{parent_path}{category.slug}/"
    category.save(update_fields=["path", "updated_at"])
    for child in category.children.all():
        _rebuild_paths(child)


@use_case(permission="catalog.change_product", audit="catalog.category.save")
def save_category(
    ctx: UseCaseContext,
    *,
    category_id: UUID | None = None,
    name: str,
    kind: str,
    parent_id: UUID | None = None,
    position: int = 0,
) -> Category:
    name = name.strip()
    parent = Category.objects.get(pk=parent_id) if parent_id else None
    if parent and parent.kind != kind:
        raise BusinessRuleViolation(
            "category_kind", "La catégorie parente n'est pas du même type.", field="parent"
        )
    slug = slugify(name)[:80] or "categorie"
    siblings = Category.objects.filter(parent=parent)
    if siblings.filter(slug=slug).exclude(pk=category_id).exists():
        raise BusinessRuleViolation(
            "duplicate", "Une catégorie de ce nom existe déjà à cet endroit.", field="name"
        )
    if category_id:
        category = Category.objects.select_for_update().get(pk=category_id)
        node = parent
        while node is not None:
            if node.pk == category.pk:
                raise BusinessRuleViolation("cycle", "Une catégorie ne peut pas être sa propre parente.")
            node = node.parent
        category.name, category.slug, category.kind = name, slug, kind
        category.parent, category.position = parent, position
        category.save()
    else:
        category = Category.objects.create(
            name=name, slug=slug, kind=kind, parent=parent, position=position, path=""
        )
    _rebuild_paths(category)
    ctx.audit(category, name=name, kind=kind, parent_id=str(parent_id or ""))
    return category


@use_case(permission="catalog.change_product", audit="catalog.brand.save")
def save_brand(
    ctx: UseCaseContext, *, brand_id: UUID | None = None, name: str, oem_make_id: UUID | None = None
) -> Brand:
    name = name.strip()
    if Brand.objects.filter(name__iexact=name).exclude(pk=brand_id).exists():
        raise BusinessRuleViolation("duplicate", "Cette marque existe déjà.", field="name")
    if brand_id:
        brand = Brand.objects.select_for_update().get(pk=brand_id)
        brand.name, brand.oem_make_id = name, oem_make_id
        brand.save(update_fields=["name", "oem_make", "updated_at"])
    else:
        slug, n = slugify(name)[:80] or "marque", 2
        base = slug
        while Brand.objects.filter(slug=slug).exists():
            slug, n = f"{base}-{n}", n + 1
        brand = Brand.objects.create(name=name, slug=slug, oem_make_id=oem_make_id)
    ctx.audit(brand, name=name)
    return brand
