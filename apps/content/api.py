"""Façade publique du module `content`.

Seul point d'entrée autorisé pour les autres modules (règle R2).
Fonctions et DTO immuables uniquement.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from uuid import UUID

from django.utils.safestring import SafeString

from apps.content.domain.text import render
from apps.content.models import Banner, FaqEntry, LegalDocument, LegalDocumentVersion, Showcase
from apps.content.services.content import (
    delete_faq,
    end_banner,
    publish_legal_draft,
    save_banner,
    save_faq,
    save_legal_draft,
    set_showcase,
)
from apps.core import files, time

LegalKind = LegalDocument.Kind
FaqTheme = FaqEntry.Theme
BannerSlot = Banner.Slot
ShowcaseSlot = Showcase.Slot
ShowcaseMode = Showcase.Mode


@dataclass(frozen=True, slots=True)
class LegalVersionView:
    id: UUID
    kind: str
    kind_label: str
    version_no: int
    body: str
    html: SafeString
    change_summary: str
    effective_from: date | None
    published_at: datetime | None


def _legal(v: LegalDocumentVersion) -> LegalVersionView:
    return LegalVersionView(
        id=v.pk,
        kind=v.document.kind,
        kind_label=v.document.get_kind_display(),
        version_no=v.version_no,
        body=v.body,
        html=render(v.body),
        change_summary=v.change_summary,
        effective_from=v.effective_from,
        published_at=v.published_at,
    )


def current_legal(kind: str) -> LegalVersionView | None:
    """Version publiée la plus récente, ou None si le document n'est pas encore publié."""
    v = (
        LegalDocumentVersion.objects.select_related("document")
        .filter(document__kind=kind, published_at__isnull=False)
        .order_by("-version_no")
        .first()
    )
    return _legal(v) if v else None


def current_legal_version_id(kind: str) -> UUID | None:
    v = current_legal(kind)
    return v.id if v else None


def legal_version(version_id: UUID) -> LegalVersionView:
    return _legal(LegalDocumentVersion.objects.select_related("document").get(pk=version_id))


def legal_versions(kind: str) -> list[LegalVersionView]:
    qs = (
        LegalDocumentVersion.objects.select_related("document")
        .filter(document__kind=kind)
        .order_by("-version_no")
    )
    return [_legal(v) for v in qs]


def legal_draft(kind: str) -> LegalVersionView | None:
    v = (
        LegalDocumentVersion.objects.select_related("document")
        .filter(document__kind=kind, published_at__isnull=True)
        .first()
    )
    return _legal(v) if v else None


def unpublished_legal_kinds() -> list[str]:
    published = set(
        LegalDocumentVersion.objects.filter(published_at__isnull=False).values_list(
            "document__kind", flat=True
        )
    )
    return [k for k in LegalKind.values if k not in published]


@dataclass(frozen=True, slots=True)
class FaqView:
    id: UUID
    theme: str
    theme_label: str
    question: str
    answer: str
    html: SafeString
    position: int
    is_published: bool


def faq(*, published_only: bool = True) -> list[FaqView]:
    qs = FaqEntry.objects.all()
    if published_only:
        qs = qs.filter(is_published=True)
    return [
        FaqView(
            e.pk,
            e.theme,
            e.get_theme_display(),
            e.question,
            e.answer,
            render(e.answer),
            e.position,
            e.is_published,
        )
        for e in qs
    ]


def faq_by_theme() -> list[tuple[str, list[FaqView]]]:
    """FAQ publiée, ordonnée par thème (CNT-04)."""
    groups: dict[str, list[FaqView]] = {}
    for entry in faq():
        groups.setdefault(entry.theme_label, []).append(entry)
    return list(groups.items())


@dataclass(frozen=True, slots=True)
class BannerView:
    id: UUID
    slot: str
    slot_label: str
    title: str
    text: str
    link: str
    image_url: str
    starts_at: datetime
    ends_at: datetime
    position: int
    is_live: bool


def _banner(b: Banner, now: datetime) -> BannerView:
    image_url = files.public_url(b.image.key) if b.image_id else ""
    return BannerView(
        b.pk,
        b.slot,
        b.get_slot_display(),
        b.title,
        b.text,
        b.link,
        image_url,
        b.starts_at,
        b.ends_at,
        b.position,
        b.starts_at <= now < b.ends_at,
    )


def live_banners(slot: str) -> list[BannerView]:
    """Bannières en cours de diffusion pour un emplacement (CNT-02)."""
    now = time.now()
    qs = Banner.objects.select_related("image").filter(slot=slot, starts_at__lte=now, ends_at__gt=now)
    return [_banner(b, now) for b in qs]


def banners(*, include_past: bool = False) -> list[BannerView]:
    now = time.now()
    qs = Banner.objects.select_related("image")
    if not include_past:
        qs = qs.filter(ends_at__gt=now)
    return [_banner(b, now) for b in qs]


@dataclass(frozen=True, slots=True)
class ShowcaseView:
    slot: str
    slot_label: str
    mode: str
    product_ids: tuple[UUID, ...]


def showcase(slot: str) -> ShowcaseView:
    s, _ = Showcase.objects.get_or_create(slot=slot)
    return ShowcaseView(
        s.slot, s.get_slot_display(), s.mode, tuple(s.items.values_list("product_id", flat=True))
    )


def can_manage(user) -> bool:
    return user.has_perm("content.manage_content")


__all__ = [
    "BannerSlot",
    "BannerView",
    "FaqTheme",
    "FaqView",
    "LegalKind",
    "LegalVersionView",
    "ShowcaseMode",
    "ShowcaseSlot",
    "ShowcaseView",
    "banners",
    "can_manage",
    "current_legal",
    "current_legal_version_id",
    "delete_faq",
    "end_banner",
    "faq",
    "faq_by_theme",
    "legal_draft",
    "legal_version",
    "legal_versions",
    "live_banners",
    "publish_legal_draft",
    "render",
    "save_banner",
    "save_faq",
    "save_legal_draft",
    "set_showcase",
    "showcase",
    "unpublished_legal_kinds",
]
