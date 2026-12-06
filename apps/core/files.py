"""Contrôle des fichiers téléversés (ARCHITECTURE.md §5.12).

Type vérifié par signature binaire, taille plafonnée, image réencodée par
Pillow (métadonnées EXIF supprimées), limite de pixels.
"""

from __future__ import annotations

import hashlib
import io
from dataclasses import dataclass

from PIL import Image

from apps.core.errors import BusinessRuleViolation

MAX_UPLOAD_BYTES = 15 * 1024 * 1024
Image.MAX_IMAGE_PIXELS = 40_000_000

SIGNATURES: tuple[tuple[bytes, str], ...] = (
    (b"\xff\xd8\xff", "image/jpeg"),
    (b"\x89PNG\r\n\x1a\n", "image/png"),
    (b"%PDF-", "application/pdf"),
)


IMAGE_TYPES = {"image/jpeg", "image/png", "image/webp"}


def sniff(head: bytes) -> str | None:
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "image/webp"
    for magic, mime in SIGNATURES:
        if head.startswith(magic):
            return mime
    return None


@dataclass(frozen=True, slots=True)
class CleanFile:
    content: bytes
    mime_type: str
    sha256: str


def clean_upload(data: bytes, *, allowed: set[str]) -> CleanFile:
    if len(data) > MAX_UPLOAD_BYTES:
        raise BusinessRuleViolation("file_too_large", "Fichier trop volumineux (15 Mo au plus).")
    mime = sniff(data[:16])
    if mime is None or mime not in allowed:
        raise BusinessRuleViolation("file_type", "Type de fichier non accepté.")
    if mime.startswith("image/"):
        try:
            with Image.open(io.BytesIO(data)) as img:
                img.verify()
            with Image.open(io.BytesIO(data)) as img:
                img = img.convert("RGB") if img.mode not in ("RGB", "RGBA") else img
                out = io.BytesIO()
                fmt = {"image/jpeg": "JPEG", "image/png": "PNG", "image/webp": "WEBP"}[mime]
                img.save(out, format=fmt, quality=88)  # réencodage : EXIF non recopié
                data = out.getvalue()
        except (Image.DecompressionBombError, OSError, SyntaxError) as exc:
            raise BusinessRuleViolation("file_invalid", "Image illisible ou trop grande.") from exc
    return CleanFile(content=data, mime_type=mime, sha256=hashlib.sha256(data).hexdigest())


# --- Stockage (compartiments public et privé) -------------------------------------------------

PRIVATE_URL_MAX_AGE = 300  # secondes : URL signée de courte durée (ACC-03)
_EXTENSIONS = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp", "application/pdf": "pdf"}


def _storage(bucket: str):
    from django.core.files.storage import storages

    return storages["public_files" if bucket == "public" else "private_files"]


def store_file(
    clean: CleanFile, *, bucket: str, owner_module: str, original_name: str = "", prefix: str = ""
):
    """Écrit le contenu dans son compartiment et l'enregistre (`StoredFile`).

    À appeler dans la transaction.
    """
    from django.core.files.base import ContentFile

    from apps.core.models import StoredFile
    from apps.core.models.base import uuid7

    ident = uuid7()
    ext = _EXTENSIONS.get(clean.mime_type, "bin")
    key = f"{owner_module}/{prefix.strip('/') + '/' if prefix else ''}{ident}.{ext}"
    storage = _storage(bucket)
    saved = storage.save(key, ContentFile(clean.content))
    record = StoredFile.objects.create(
        id=ident,
        bucket=bucket,
        key=saved,
        sha256=clean.sha256,
        size=len(clean.content),
        mime_type=clean.mime_type,
        original_name=original_name[:255],
        owner_module=owner_module,
    )
    return record


def store_bytes(data: bytes, *, mime_type: str, bucket: str, owner_module: str, key: str) -> str:
    """Écrit un fichier dérivé (variante d'image) à une clé donnée. Renvoie la clé réelle."""
    from django.core.files.base import ContentFile

    storage = _storage(bucket)
    if storage.exists(key):
        storage.delete(key)
    return storage.save(key, ContentFile(data))


def read_file(stored) -> bytes:
    with _storage(stored.bucket).open(stored.key, "rb") as fh:
        return fh.read()


def public_url(key: str) -> str:
    return _storage("public").url(key)


def signed_private_url(stored) -> str:
    """URL signée valable `PRIVATE_URL_MAX_AGE` secondes. L'appelant a vérifié la politique objet."""
    from django.core import signing
    from django.urls import reverse

    token = signing.dumps({"k": stored.key}, salt="core.private_file")
    return reverse("private_file", args=[token])


def resolve_private_token(token: str) -> str | None:
    from django.core import signing

    try:
        data = signing.loads(token, salt="core.private_file", max_age=PRIVATE_URL_MAX_AGE)
    except signing.BadSignature:
        return None
    return data.get("k")
