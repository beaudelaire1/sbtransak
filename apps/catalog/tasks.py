"""Tâches du module `catalog`."""

from __future__ import annotations

import io

from django.tasks import task
from PIL import Image

WIDTHS = (320, 640, 1024, 1600)
FORMATS = (("avif", "AVIF", 55), ("webp", "WEBP", 78))


@task
def build_image_variants(image_id: str) -> dict:
    """Variantes AVIF et WebP aux largeurs 320, 640, 1024 et 1600 px (ARCHITECTURE §5.12). Idempotent."""
    from apps.catalog.models import ProductImage
    from apps.core.files import read_file, store_bytes

    image = ProductImage.objects.select_related("file").filter(pk=image_id).first()
    if image is None:
        return {}
    source = Image.open(io.BytesIO(read_file(image.file)))
    source = source.convert("RGB")
    variants: dict[str, dict[str, str]] = {}
    base = image.file.key.rsplit(".", 1)[0]
    for width in WIDTHS:
        if width > source.width and width != WIDTHS[0]:
            continue
        ratio = min(1.0, width / source.width)
        resized = source.resize(
            (max(1, round(source.width * ratio)), max(1, round(source.height * ratio))), Image.LANCZOS
        )
        for ext, fmt, quality in FORMATS:
            out = io.BytesIO()
            resized.save(out, format=fmt, quality=quality)
            key = store_bytes(
                out.getvalue(),
                mime_type=f"image/{ext}",
                bucket="public",
                owner_module="catalog",
                key=f"{base}-{width}.{ext}",
            )
            variants.setdefault(ext, {})[str(width)] = key
    ProductImage.objects.filter(pk=image.pk).update(variants=variants)
    return variants
