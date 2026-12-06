"""Cas d'usage des contenus (SPEC §5.16). Permission : `content.manage_content`."""

from __future__ import annotations

from datetime import date, datetime
from uuid import UUID

from apps.content.events import LegalDocumentPublished
from apps.content.models import Banner, FaqEntry, LegalDocument, LegalDocumentVersion, Showcase, ShowcaseItem
from apps.core import time
from apps.core.errors import BusinessRuleViolation
from apps.core.usecase import UseCaseContext, use_case

PERM = "content.manage_content"


def _check_link(link: str) -> str:
    link = link.strip()
    if link and not (link.startswith("/") and not link.startswith("//")) and not link.startswith("https://"):
        raise BusinessRuleViolation("link", "Lien interne (/…) ou adresse https:// uniquement.", field="link")
    return link


@use_case(permission=PERM, audit="content.legal.save_draft")
def save_legal_draft(
    ctx: UseCaseContext, *, kind: str, body: str, change_summary: str = "", effective_from: date | None = None
) -> LegalDocumentVersion:
    """Crée ou met à jour l'unique brouillon d'un document légal.

    Une version publiée n'est jamais modifiée.
    """
    if not body.strip():
        raise BusinessRuleViolation("body", "Le texte est vide.", field="body")
    document = LegalDocument.objects.select_for_update().get(kind=kind)
    draft = document.versions.filter(published_at__isnull=True).first()
    if draft is None:
        last = document.versions.order_by("-version_no").first()
        draft = LegalDocumentVersion(document=document, version_no=(last.version_no + 1) if last else 1)
    draft.body = body.strip()
    draft.change_summary = change_summary.strip()[:300]
    draft.effective_from = effective_from
    draft.save()
    ctx.audit(draft, kind=kind, version_no=draft.version_no)
    return draft


@use_case(permission=PERM, audit="content.legal.publish")
def publish_legal_draft(ctx: UseCaseContext, *, kind: str) -> LegalDocumentVersion:
    """Publie le brouillon : la version devient figée (CNT-01) et remplace la précédente."""
    document = LegalDocument.objects.select_for_update().get(kind=kind)
    draft = document.versions.filter(published_at__isnull=True).first()
    if draft is None:
        raise BusinessRuleViolation("no_draft", "Aucun brouillon à publier.")
    if "[à compléter]" in draft.body:
        raise BusinessRuleViolation(
            "placeholders", "Le texte contient encore des mentions « [à compléter] ».", field="body"
        )
    draft.published_at = time.now()
    draft.published_by = ctx.actor
    draft.effective_from = draft.effective_from or time.business_date()
    draft.save(update_fields=["published_at", "published_by", "effective_from", "updated_at"])
    ctx.audit(draft, kind=kind, version_no=draft.version_no)
    ctx.emit(LegalDocumentPublished(version_id=draft.pk, kind=kind, version_no=draft.version_no))
    return draft


@use_case(permission=PERM, audit="content.faq.save")
def save_faq(
    ctx: UseCaseContext,
    *,
    entry_id: UUID | None = None,
    theme: str,
    question: str,
    answer: str,
    position: int = 0,
    is_published: bool = True,
) -> FaqEntry:
    if theme not in FaqEntry.Theme.values:
        raise BusinessRuleViolation("theme", "Thème inconnu.", field="theme")
    if not question.strip() or not answer.strip():
        raise BusinessRuleViolation("faq", "La question et la réponse sont obligatoires.")
    entry = FaqEntry.objects.select_for_update().get(pk=entry_id) if entry_id else FaqEntry()
    entry.theme, entry.question, entry.answer = theme, question.strip()[:200], answer.strip()
    entry.position, entry.is_published = max(0, position), is_published
    entry.save()
    ctx.audit(entry, question=entry.question, is_published=is_published)
    return entry


@use_case(permission=PERM, audit="content.faq.delete")
def delete_faq(ctx: UseCaseContext, *, entry_id: UUID) -> None:
    entry = FaqEntry.objects.get(pk=entry_id)
    ctx.audit(entry, question=entry.question)
    entry.delete()


@use_case(permission=PERM, audit="content.banner.save")
def save_banner(
    ctx: UseCaseContext,
    *,
    banner_id: UUID | None = None,
    slot: str,
    title: str,
    text: str = "",
    link: str = "",
    starts_at: datetime,
    ends_at: datetime,
    position: int = 0,
    image: bytes | None = None,
    image_name: str = "",
) -> Banner:
    if slot not in Banner.Slot.values:
        raise BusinessRuleViolation("slot", "Emplacement inconnu.", field="slot")
    if ends_at <= starts_at:
        raise BusinessRuleViolation("period", "La fin doit suivre le début.", field="ends_at")
    banner = Banner.objects.select_for_update().get(pk=banner_id) if banner_id else Banner()
    banner.slot, banner.title, banner.text = slot, title.strip()[:120], text.strip()[:240]
    banner.link, banner.starts_at, banner.ends_at, banner.position = (
        _check_link(link),
        starts_at,
        ends_at,
        max(0, position),
    )
    if image:
        from apps.core.files import IMAGE_TYPES, clean_upload, store_file

        banner.image = store_file(
            clean_upload(image, allowed=IMAGE_TYPES),
            bucket="public",
            owner_module="content",
            original_name=image_name,
            prefix="banners",
        )
    banner.save()
    ctx.audit(banner, slot=slot, title=banner.title)
    return banner


@use_case(permission=PERM, audit="content.banner.end")
def end_banner(ctx: UseCaseContext, *, banner_id: UUID) -> None:
    """Arrête la diffusion maintenant. Une bannière jamais diffusée est supprimée."""
    banner = Banner.objects.select_for_update().get(pk=banner_id)
    now = time.now()
    ctx.audit(("content.Banner", str(banner_id)), title=banner.title)
    if banner.starts_at >= now:
        banner.delete()
    elif banner.ends_at > now:
        banner.ends_at = now
        banner.save(update_fields=["ends_at", "updated_at"])


@use_case(permission=PERM, audit="content.showcase.set")
def set_showcase(ctx: UseCaseContext, *, slot: str, mode: str, product_ids: list[UUID]) -> Showcase:
    if mode not in Showcase.Mode.values:
        raise BusinessRuleViolation("mode", "Mode inconnu.", field="mode")
    showcase = Showcase.objects.select_for_update().get(slot=slot)
    showcase.mode = mode
    showcase.save(update_fields=["mode", "updated_at"])
    showcase.items.all().delete()
    ShowcaseItem.objects.bulk_create(
        ShowcaseItem(showcase=showcase, product_id=pid, position=i)
        for i, pid in enumerate(dict.fromkeys(product_ids))
    )
    ctx.audit(showcase, mode=mode, products=[str(p) for p in product_ids])
    return showcase
