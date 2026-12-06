"""Façade publique du module `catalog`."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from uuid import UUID

from django.db.models import DecimalField, Subquery, Value
from django.db.models.functions import Coalesce

from apps.catalog.domain.pricing import PriceBreakdown, PromotionRule, compute
from apps.catalog.domain.states import (
    PublicationStatus,
    register_archive_guard,
    register_publish_guard,
)
from apps.catalog.domain.states import (
    publication_problems as _problems,
)
from apps.catalog.models import Brand, Category, Product, ProductImage, Promotion, SlugHistory
from apps.catalog.selectors.pricing import annotate_prices, best_discount, price_of
from apps.catalog.services.favorites import add_favorite, remove_favorite  # noqa: E402
from apps.catalog.services.images import add_image, remove_image, reorder_images, update_image
from apps.catalog.services.products import (
    change_price,
    create_product,
    refresh_search,
    set_list_price,
    update_details,
)
from apps.catalog.services.promotions import save_promotion
from apps.catalog.services.publication import archive_product, publish_product, unpublish, unpublish_product
from apps.catalog.services.taxonomy import save_brand, save_category
from apps.core.files import public_url

MONEY = DecimalField(max_digits=12, decimal_places=2)


@dataclass(frozen=True, slots=True)
class ImageView:
    id: UUID
    url: str
    alt: str
    position: int
    avif_srcset: str = ""
    webp_srcset: str = ""

    @property
    def thumb(self) -> str:
        return self.url


def _image(img: ProductImage) -> ImageView:
    def srcset(fmt: str) -> str:
        return ", ".join(
            f"{public_url(k)} {w}w"
            for w, k in sorted(img.variants.get(fmt, {}).items(), key=lambda x: int(x[0]))
        )

    return ImageView(
        id=img.pk,
        url=public_url(img.file.key),
        alt=img.alt_text,
        position=img.position,
        avif_srcset=srcset("avif"),
        webp_srcset=srcset("webp"),
    )


@dataclass(frozen=True, slots=True)
class CategoryView:
    id: UUID
    name: str
    slug: str
    kind: str
    parent_id: UUID | None
    path: str
    position: int
    is_leaf: bool = True

    @property
    def depth(self) -> int:
        return max(0, self.path.count("/") - 2)


@dataclass(frozen=True, slots=True)
class BrandView:
    id: UUID
    name: str
    slug: str


@dataclass(frozen=True, slots=True)
class ProductView:
    id: UUID
    kind: str
    sku: str
    title: str
    slug: str
    description: str
    category_id: UUID | None
    category_name: str
    list_price: Decimal
    tax_category: str
    status: str
    status_label: str
    published_at: datetime | None
    version: int
    price: PriceBreakdown
    images: tuple[ImageView, ...] = field(default_factory=tuple)

    @property
    def is_public(self) -> bool:
        return self.status == PublicationStatus.PUBLISHED

    @property
    def main_image(self) -> ImageView | None:
        return self.images[0] if self.images else None


@dataclass(frozen=True, slots=True)
class PromotionView:
    id: UUID
    name: str
    kind: str
    value: Decimal
    starts_at: datetime
    ends_at: datetime
    is_active: bool
    version: int
    product_ids: tuple[UUID, ...]
    category_ids: tuple[UUID, ...]

    @property
    def label(self) -> str:
        return (
            f"−{self.value.normalize():f} %"
            if self.kind == "PERCENT"
            else f"−{self.value:.2f} €".replace(".", ",")
        )


def _product(p: Product, *, with_images: bool = True) -> ProductView:
    images = tuple(_image(i) for i in p.images.select_related("file").all()) if with_images else ()
    return ProductView(
        id=p.pk,
        kind=p.kind,
        sku=p.sku,
        title=p.title,
        slug=p.slug,
        description=p.description,
        category_id=p.category_id,
        category_name=p.category.name if p.category_id else "",
        list_price=p.list_price,
        tax_category=p.tax_category,
        status=p.status,
        status_label=p.get_status_display(),
        published_at=p.published_at,
        version=p.version,
        price=price_of(p),
        images=images,
    )


def get_product(product_id: UUID) -> ProductView:
    return _product(Product.objects.select_related("category").get(pk=product_id))


def product_by_slug(slug: str) -> tuple[ProductView | None, str | None]:
    """(produit, None) si le slug est courant ; (None, nouveau_slug) s'il a changé (301, CAT-06)."""
    p = Product.objects.select_related("category").filter(slug=slug).first()
    if p is not None:
        return _product(p), None
    old = SlugHistory.objects.select_related("product").filter(slug=slug).first()
    return None, (old.product.slug if old else None)


@dataclass(frozen=True, slots=True)
class SitemapEntry:
    kind: str
    slug: str
    updated_at: datetime


def public_products_for_sitemap(limit: int = 45000) -> list[SitemapEntry]:
    qs = (
        Product.objects.filter(status=PublicationStatus.PUBLISHED)
        .order_by("-updated_at")
        .values_list("kind", "slug", "updated_at")
    )
    return [SitemapEntry(*row) for row in qs[:limit]]


def staff_products(
    *,
    query: str = "",
    kind: str = "",
    status: str = "",
    product_ids=None,
    category_ids=None,
    limit: int = 500,
) -> list[ProductView]:
    """Liste de gestion (sans images) : recherche par titre ou référence interne, filtres simples."""
    from django.db.models import Q

    qs = Product.objects.select_related("category").order_by("title")
    if kind:
        qs = qs.filter(kind=kind)
    if status:
        qs = qs.filter(status=status)
    if category_ids is not None:
        qs = qs.filter(category_id__in=list(category_ids))
    if product_ids is not None:
        qs = qs.filter(pk__in=list(product_ids))
    if query:
        qs = qs.filter(Q(title__icontains=query) | Q(sku__iexact=query.strip()))
    return [_product(p, with_images=False) for p in qs[:limit]]


def choice_sets() -> dict[str, list[tuple[str, str]]]:
    return {
        "tax": list(Product.TaxCategory.choices),
        "category_kind": list(Category.Kind.choices),
        "promotion_kind": list(Promotion.Kind.choices),
        "status": list(PublicationStatus.choices),
    }


def product_id_by_sku(sku: str, *, public_only: bool = True) -> UUID | None:
    qs = Product.objects.filter(sku__iexact=sku.strip())
    if public_only:
        qs = qs.filter(status=PublicationStatus.PUBLISHED)
    return qs.values_list("pk", flat=True).first()


def products_by_ids(ids, *, with_images: bool = True) -> dict[UUID, ProductView]:
    qs = Product.objects.filter(pk__in=list(ids)).select_related("category")
    if with_images:
        qs = qs.prefetch_related("images__file")
    return {p.pk: _product(p, with_images=with_images) for p in qs}


def main_images(product_ids) -> dict[UUID, ImageView]:
    out: dict[UUID, ImageView] = {}
    for img in (
        ProductImage.objects.filter(product_id__in=list(product_ids))
        .select_related("file")
        .order_by("product_id", "position")
    ):
        out.setdefault(img.product_id, _image(img))
    return out


def discount_subquery(
    *, product_ref: str, price_ref: str, path_ref: str, at: datetime | None = None
) -> Coalesce:
    """Expression SQL de la remise, pour trier et filtrer par prix effectif depuis un autre module."""
    return Coalesce(
        Subquery(best_discount(product_ref, price_ref, path_ref, at=at), output_field=MONEY),
        Value(Decimal("0.00")),
        output_field=MONEY,
    )


def publication_problems(product_id: UUID) -> list[str]:
    return _problems(Product.objects.get(pk=product_id))


def categories(kind: str | None = None) -> list[CategoryView]:
    qs = Category.objects.all()
    if kind:
        qs = qs.filter(kind=kind)
    parents = set(Category.objects.exclude(parent=None).values_list("parent_id", flat=True))
    return [
        CategoryView(
            id=c.pk,
            name=c.name,
            slug=c.slug,
            kind=c.kind,
            parent_id=c.parent_id,
            path=c.path,
            position=c.position,
            is_leaf=c.pk not in parents,
        )
        for c in qs.order_by("path")
    ]


def category_by_slug(kind: str, slug: str) -> CategoryView | None:
    return next((c for c in categories(kind) if c.slug == slug), None)


def category_ids_under(category_id: UUID) -> list[UUID]:
    path = Category.objects.values_list("path", flat=True).get(pk=category_id)
    return list(Category.objects.filter(path__startswith=path).values_list("pk", flat=True))


def brands() -> list[BrandView]:
    return [BrandView(id=b.pk, name=b.name, slug=b.slug) for b in Brand.objects.all()]


def brand_by_slug(slug: str) -> BrandView | None:
    b = Brand.objects.filter(slug=slug).first()
    return BrandView(id=b.pk, name=b.name, slug=b.slug) if b else None


def promotions(*, active_only: bool = False) -> list[PromotionView]:
    from apps.core import time

    qs = Promotion.objects.prefetch_related("targets")
    if active_only:
        now = time.now()
        qs = qs.filter(is_active=True, starts_at__lte=now, ends_at__gt=now)
    return [
        PromotionView(
            id=p.pk,
            name=p.name,
            kind=p.kind,
            value=p.value,
            starts_at=p.starts_at,
            ends_at=p.ends_at,
            is_active=p.is_active,
            version=p.version,
            product_ids=tuple(t.product_id for t in p.targets.all() if t.product_id),
            category_ids=tuple(t.category_id for t in p.targets.all() if t.category_id),
        )
        for p in qs
    ]


def discounted_product_ids(kind: str | None = None) -> list[UUID]:
    """Produits publiés ayant une promotion active (page /promotions/)."""
    qs = annotate_prices(Product.objects.filter(status=PublicationStatus.PUBLISHED))
    if kind:
        qs = qs.filter(kind=kind)
    return list(qs.filter(discount__gt=0).values_list("pk", flat=True))


def search_product_ids(
    query: str, *, kind: str | None = None, public_only: bool = True, limit: int = 200
) -> list[UUID]:
    """Recherche plein texte (PUB-08) : titre, référence, termes indexés, description ; tolère accents et
    fautes légères (trigrammes en repli)."""
    from django.contrib.postgres.search import SearchQuery, SearchRank, TrigramWordSimilarity
    from django.db.models import F, Q

    query = query.strip()
    if not query:
        return []
    qs = Product.objects.all()
    if public_only:
        qs = qs.filter(status=PublicationStatus.PUBLISHED)
    if kind:
        qs = qs.filter(kind=kind)
    sq = SearchQuery(query, config="french_unaccent", search_type="websearch")
    exact = list(
        qs.filter(Q(search_vector=sq) | Q(sku__iexact=query))
        .annotate(rank=SearchRank(F("search_vector"), sq))
        .order_by("-rank", "-published_at")
        .values_list("pk", flat=True)[:limit]
    )
    if exact:
        return exact
    return list(
        qs.annotate(sim=TrigramWordSimilarity(query, "title"))
        .filter(sim__gte=0.35)
        .order_by("-sim")
        .values_list("pk", flat=True)[:limit]
    )


# --- Favoris (ACC-04) ------------------------------------------------------------------------


def favorite_product_ids(user_id) -> list[UUID]:
    from apps.catalog.models import Favorite

    return list(Favorite.objects.filter(user_id=user_id).values_list("product_id", flat=True))


def is_favorite(user_id, product_id: UUID) -> bool:
    from apps.catalog.models import Favorite

    return Favorite.objects.filter(user_id=user_id, product_id=product_id).exists()


def users_following(product_id: UUID) -> list[UUID]:
    from apps.catalog.models import Favorite

    return list(Favorite.objects.filter(product_id=product_id).values_list("user_id", flat=True))


def forget_favorites(user_id) -> int:
    """Suppression du compte (ACC-05)."""
    from apps.catalog.models import Favorite

    return Favorite.objects.filter(user_id=user_id).delete()[0]


def published_product_ids(kind: str) -> list[UUID]:
    """Produits publiés d'un type (VEHICLE ou PART), pour les indicateurs."""
    return list(
        Product.objects.filter(kind=kind, status=PublicationStatus.PUBLISHED).values_list("id", flat=True)
    )


__all__ = [
    "published_product_ids",
    "add_favorite",
    "favorite_product_ids",
    "forget_favorites",
    "is_favorite",
    "remove_favorite",
    "users_following",
    "BrandView",
    "CategoryView",
    "ImageView",
    "PriceBreakdown",
    "ProductView",
    "PromotionRule",
    "PromotionView",
    "PublicationStatus",
    "add_image",
    "annotate_prices",
    "archive_product",
    "brand_by_slug",
    "brands",
    "categories",
    "change_price",
    "category_by_slug",
    "category_ids_under",
    "compute",
    "create_product",
    "discount_subquery",
    "discounted_product_ids",
    "get_product",
    "main_images",
    "product_by_slug",
    "choice_sets",
    "staff_products",
    "product_id_by_sku",
    "public_products_for_sitemap",
    "SitemapEntry",
    "products_by_ids",
    "promotions",
    "publication_problems",
    "publish_product",
    "refresh_search",
    "register_archive_guard",
    "register_publish_guard",
    "remove_image",
    "reorder_images",
    "save_brand",
    "save_category",
    "save_promotion",
    "search_product_ids",
    "set_list_price",
    "unpublish",
    "unpublish_product",
    "update_details",
    "update_image",
]
