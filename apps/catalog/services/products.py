"""Fiche produit : création, détails, prix, slug et index de recherche (CAT-01, CAT-06, CAT-08)."""

from __future__ import annotations

from decimal import Decimal
from uuid import UUID

from django.contrib.postgres.search import SearchVector
from django.db.models import Value
from django.utils.text import slugify

from apps.catalog.events import PriceChanged
from apps.catalog.models import Category, Product, SlugHistory
from apps.core.errors import BusinessRuleViolation
from apps.core.sequences import next_number
from apps.core.usecase import UseCaseContext, use_case

SEARCH_CONFIG = "french_unaccent"
SKU_PREFIX = {"VEHICLE": "VH", "PART": "PC"}


def _unique_slug(title: str, *, exclude: UUID | None = None) -> str:
    base = slugify(title)[:150].strip("-") or "produit"
    slug, n = base, 2
    while (
        Product.objects.filter(slug=slug).exclude(pk=exclude).exists()
        or SlugHistory.objects.filter(slug=slug).exclude(product_id=exclude).exists()
    ):
        slug, n = f"{base}-{n}", n + 1
    return slug


def _check_category(category_id: UUID | None, kind: str) -> None:
    if category_id is None:
        return
    category = Category.objects.get(pk=category_id)
    if category.kind != kind:
        raise BusinessRuleViolation(
            "category_kind", "Cette catégorie n'est pas du bon type.", field="category"
        )
    if category.children.exists():
        raise BusinessRuleViolation(
            "category_leaf", "Choisissez une sous-catégorie (catégorie sans enfant).", field="category"
        )


def create_product(
    ctx: UseCaseContext,
    *,
    kind: str,
    title: str,
    category_id: UUID | None,
    description: str = "",
    list_price: Decimal = Decimal("0"),
    tax_category: str = Product.TaxCategory.STANDARD,
    sku: str = "",
) -> UUID:
    """Appelé dans la transaction du cas d'usage de `vehicles` ou `parts` (permission vérifiée par lui)."""
    _check_category(category_id, kind)
    if list_price and not ctx.has_perm("catalog.manage_prices"):
        raise BusinessRuleViolation(
            "price_permission", "Vous ne pouvez pas fixer le prix de vente.", field="list_price"
        )
    if list_price < 0:
        raise BusinessRuleViolation("price_negative", "Le prix ne peut pas être négatif.", field="list_price")
    sku = sku.strip().upper()
    if sku:
        if Product.objects.filter(sku=sku).exists():
            raise BusinessRuleViolation("duplicate_sku", "Cette référence interne existe déjà.", field="sku")
    else:
        sku = f"{SKU_PREFIX[kind]}-{next_number(f'sku-{kind}', 'all'):06d}"
    product = Product.objects.create(
        kind=kind,
        sku=sku,
        title=title.strip(),
        slug=_unique_slug(title),
        description=description.strip(),
        category_id=category_id,
        list_price=list_price,
        tax_category=tax_category,
    )
    return product.pk


def update_details(
    ctx: UseCaseContext,
    *,
    product_id: UUID,
    expected_version: int,
    title: str,
    category_id: UUID | None,
    description: str,
    tax_category: str,
    slug: str | None = None,
) -> None:
    """Détails hors prix. Un nouveau slug conserve l'ancien pour la redirection 301 (CAT-06)."""
    product = Product.objects.select_for_update().get(pk=product_id)
    _check_category(category_id, product.kind)
    fields = ["title", "category", "description", "tax_category"]
    product.title, product.category_id = title.strip(), category_id
    product.description, product.tax_category = description.strip(), tax_category
    if slug is not None:
        new_slug = slugify(slug)[:180]
        if new_slug and new_slug != product.slug:
            if Product.objects.filter(slug=new_slug).exclude(pk=product.pk).exists() or (
                SlugHistory.objects.filter(slug=new_slug).exclude(product=product).exists()
            ):
                raise BusinessRuleViolation(
                    "duplicate_slug", "Cette adresse est déjà utilisée.", field="slug"
                )
            SlugHistory.objects.filter(slug=new_slug, product=product).delete()
            SlugHistory.objects.create(product=product, slug=product.slug)
            product.slug = new_slug
            fields.append("slug")
    product.save_versioned(expected_version=expected_version, update_fields=fields)


def set_list_price(ctx: UseCaseContext, *, product_id: UUID, list_price: Decimal) -> None:
    if not ctx.has_perm("catalog.manage_prices"):
        raise BusinessRuleViolation(
            "price_permission", "Vous ne pouvez pas fixer le prix de vente.", field="list_price"
        )
    if list_price < 0:
        raise BusinessRuleViolation("price_negative", "Le prix ne peut pas être négatif.", field="list_price")
    product = Product.objects.select_for_update().get(pk=product_id)
    if product.status == "PUBLISHED" and list_price <= 0:
        raise BusinessRuleViolation("price_zero", "Un produit publié doit avoir un prix supérieur à 0.")
    old = product.list_price
    if old == list_price:
        return
    Product.objects.filter(pk=product.pk).update(list_price=list_price)
    product.list_price = list_price
    ctx.emit(PriceChanged(product_id=product.pk, old_price=str(old), new_price=str(list_price)))


def refresh_search(product_id: UUID, extra_terms: str = "") -> None:
    """Met à jour `search_vector` : titre, référence et termes propres au type (modèle, références)."""
    Product.objects.filter(pk=product_id).update(
        search_vector=SearchVector("title", weight="A", config=SEARCH_CONFIG)
        + SearchVector("sku", weight="A", config=SEARCH_CONFIG)
        + SearchVector(Value(extra_terms or ""), weight="A", config=SEARCH_CONFIG)
        + SearchVector("description", weight="C", config=SEARCH_CONFIG)
    )


@use_case(permission="catalog.manage_prices", audit="catalog.product.price")
def change_price(ctx: UseCaseContext, *, product_id: UUID, list_price: Decimal) -> None:
    set_list_price(ctx, product_id=product_id, list_price=list_price)
    ctx.audit(("catalog.Product", str(product_id)), list_price=str(list_price))
