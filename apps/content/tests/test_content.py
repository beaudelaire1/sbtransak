"""Contenus : pages légales versionnées et figées, FAQ, bannières, vitrines (SPEC §5.16)."""

from datetime import timedelta
from uuid import uuid4

import pytest
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction

from apps.content import api
from apps.content.domain.text import render
from apps.content.models import LegalDocumentVersion
from apps.core import time
from apps.core.errors import BusinessRuleViolation
from conftest import make_staff

pytestmark = pytest.mark.django_db


@pytest.fixture
def editor(db):
    return make_staff("cat@example.test", "GESTIONNAIRE_CATALOGUE")


def test_seeded_drafts_are_not_published():
    assert set(api.unpublished_legal_kinds()) == {"CGV", "PRIVACY", "LEGAL_NOTICE", "COOKIES"}
    assert api.current_legal("CGV") is None
    assert api.legal_draft("CGV").version_no == 1


def test_publish_requires_completed_text_then_freezes_version(editor, ctx_for):
    with pytest.raises(BusinessRuleViolation):
        api.publish_legal_draft(ctx_for(editor), kind="LEGAL_NOTICE")
    api.save_legal_draft(
        ctx_for(editor), kind="LEGAL_NOTICE", body="## Éditeur\nSB Transak Guyane", change_summary="v1"
    )
    v1 = api.publish_legal_draft(ctx_for(editor), kind="LEGAL_NOTICE")
    assert api.current_legal("LEGAL_NOTICE").version_no == 1 and v1.effective_from == time.business_date()
    with pytest.raises(IntegrityError), transaction.atomic():
        LegalDocumentVersion.objects.filter(pk=v1.pk).update(body="modifié")
    with pytest.raises(IntegrityError), transaction.atomic():
        LegalDocumentVersion.objects.filter(pk=v1.pk).delete()
    draft = api.save_legal_draft(
        ctx_for(editor), kind="LEGAL_NOTICE", body="## Éditeur\nSB Transak Guyane SAS"
    )
    assert draft.version_no == 2
    assert api.current_legal("LEGAL_NOTICE").version_no == 1  # le brouillon n'est pas public
    api.publish_legal_draft(ctx_for(editor), kind="LEGAL_NOTICE")
    assert [v.version_no for v in api.legal_versions("LEGAL_NOTICE")] == [2, 1]
    assert api.current_legal("LEGAL_NOTICE").body.endswith("SAS")


def test_content_requires_permission(commercial, ctx_for):
    with pytest.raises(PermissionDenied):
        api.save_faq(ctx_for(commercial), theme="PARTS", question="?", answer="!")


def test_faq_grouped_by_theme_and_unpublished_hidden(editor, ctx_for):
    api.save_faq(
        ctx_for(editor), theme="PARTS", question="Livrez-vous ?", answer="Oui, à Cayenne.", position=2
    )
    api.save_faq(ctx_for(editor), theme="PARTS", question="Retrait ?", answer="Au comptoir.", position=1)
    api.save_faq(ctx_for(editor), theme="VEHICLES", question="Reprise ?", answer="Non.", is_published=False)
    groups = api.faq_by_theme()
    assert [(theme, [e.question for e in entries]) for theme, entries in groups] == [
        ("Pièces détachées", ["Retrait ?", "Livrez-vous ?"])
    ]


def test_banner_period_link_and_live_selection(editor, ctx_for):
    now = time.now()
    with pytest.raises(BusinessRuleViolation):
        api.save_banner(
            ctx_for(editor),
            slot="HOME_HERO",
            title="x",
            link="javascript:alert(1)",
            starts_at=now,
            ends_at=now + timedelta(days=1),
        )
    with pytest.raises(BusinessRuleViolation):
        api.save_banner(ctx_for(editor), slot="HOME_HERO", title="x", starts_at=now, ends_at=now)
    live = api.save_banner(
        ctx_for(editor),
        slot="HOME_HERO",
        title="Promo pneus",
        link="/promotions/",
        starts_at=now - timedelta(hours=1),
        ends_at=now + timedelta(days=3),
    )
    api.save_banner(
        ctx_for(editor),
        slot="HOME_HERO",
        title="Plus tard",
        starts_at=now + timedelta(days=1),
        ends_at=now + timedelta(days=3),
    )
    assert [b.title for b in api.live_banners("HOME_HERO")] == ["Promo pneus"]
    api.end_banner(ctx_for(editor), banner_id=live.pk)
    assert api.live_banners("HOME_HERO") == []


def test_showcase_manual_selection(editor, ctx_for):
    a, b = uuid4(), uuid4()
    api.set_showcase(ctx_for(editor), slot="FEATURED_VEHICLES", mode="MANUAL", product_ids=[b, a, b])
    view = api.showcase("FEATURED_VEHICLES")
    assert view.mode == "MANUAL" and view.product_ids == (b, a)


def test_text_renderer_escapes_html():
    html = render("## Titre <b>\nTexte **gras** <script>x</script>\n\n- un\n- deux")
    assert "<script>" not in html and "&lt;script&gt;" in html
    assert "<h2>Titre &lt;b&gt;</h2>" in html and "<strong>gras</strong>" in html and "<li>deux</li>" in html
