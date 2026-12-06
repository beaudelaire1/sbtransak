"""Gestion des contenus (SPEC §5.16, §10.3) : pages légales versionnées, FAQ, bannières, vitrines."""

from __future__ import annotations

from uuid import UUID

from django.contrib import messages
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from apps.backoffice import forms_crm as f
from apps.backoffice.web.helpers import require, run
from apps.catalog import api as catalog
from apps.content import api as content

PERM = "content.manage_content"


@require_GET
def content_home(request: HttpRequest) -> HttpResponse:
    require(request.user, PERM)
    legal = [
        (kind, label, content.current_legal(kind), content.legal_draft(kind))
        for kind, label in content.LegalKind.choices
    ]
    showcases = []
    for slot in content.ShowcaseSlot.values:
        s = content.showcase(slot)
        skus = [
            p.sku
            for pid in s.product_ids
            if (p := catalog.products_by_ids([pid], with_images=False).get(pid))
        ]
        showcases.append((s, f.ShowcaseForm(prefix=slot, initial={"mode": s.mode, "skus": ", ".join(skus)})))
    context = {
        "legal": legal,
        "faq": content.faq(published_only=False),
        "faq_form": f.FaqForm(),
        "banners": content.banners(include_past=False),
        "banner_form": f.BannerForm(),
        "showcases": showcases,
    }
    return render(request, "backoffice/content/home.html", context)


@require_http_methods(["GET", "POST"])
def legal_edit(request: HttpRequest, kind: str) -> HttpResponse:
    require(request.user, PERM)
    if kind not in content.LegalKind.values:
        raise Http404
    draft = content.legal_draft(kind)
    current = content.current_legal(kind)
    base = draft or current
    form = f.LegalDraftForm(
        request.POST or None,
        initial={
            "body": base.body if base else "",
            "change_summary": draft.change_summary if draft else "",
            "effective_from": draft.effective_from if draft else None,
        },
    )
    if request.method == "POST":
        if request.POST.get("action") == "publish":
            _, ok = run(
                request,
                content.publish_legal_draft,
                success="Version publiée. Elle est désormais figée.",
                kind=kind,
            )
            return redirect(
                "backoffice:content" if ok else "backoffice:legal_edit", **({} if ok else {"kind": kind})
            )
        if form.is_valid():
            _, ok = run(
                request,
                content.save_legal_draft,
                form=form,
                success="Brouillon enregistré.",
                kind=kind,
                **form.cleaned_data,
            )
            if ok:
                return redirect("backoffice:legal_edit", kind=kind)
    context = {
        "kind": kind,
        "label": dict(content.LegalKind.choices)[kind],
        "form": form,
        "draft": draft,
        "current": current,
        "versions": content.legal_versions(kind),
        "preview": content.render(form["body"].value() or ""),
    }
    return render(request, "backoffice/content/legal_edit.html", context, status=422 if form.errors else 200)


@require_POST
def faq_save(request: HttpRequest, entry_id: UUID | None = None) -> HttpResponse:
    require(request.user, PERM)
    if request.POST.get("action") == "delete" and entry_id:
        run(request, content.delete_faq, success="Question supprimée.", entry_id=entry_id)
        return redirect("backoffice:content")
    form = f.FaqForm(request.POST)
    if form.is_valid():
        d = form.cleaned_data
        run(
            request,
            content.save_faq,
            success="Question enregistrée.",
            entry_id=entry_id,
            theme=d["theme"],
            question=d["question"],
            answer=d["answer"],
            position=d["position"] or 0,
            is_published=d["is_published"],
        )
    else:
        messages.error(request, "Question et réponse obligatoires.")
    return redirect("backoffice:content")


@require_POST
def banner_save(request: HttpRequest, banner_id: UUID | None = None) -> HttpResponse:
    require(request.user, PERM)
    if request.POST.get("action") == "end" and banner_id:
        run(request, content.end_banner, success="Diffusion arrêtée.", banner_id=banner_id)
        return redirect("backoffice:content")
    form = f.BannerForm(request.POST, request.FILES)
    if form.is_valid():
        d = form.cleaned_data
        upload = d.pop("image")
        run(
            request, content.save_banner, success="Bannière enregistrée.", banner_id=banner_id,
            image=upload.read() if upload else None, image_name=upload.name if upload else "",
            **{**d, "position": d["position"] or 0},
        )  # fmt: skip
    else:
        messages.error(request, " ".join(e for errs in form.errors.values() for e in errs))
    return redirect("backoffice:content")


@require_POST
def showcase_save(request: HttpRequest, slot: str) -> HttpResponse:
    require(request.user, PERM)
    if slot not in content.ShowcaseSlot.values:
        raise Http404
    form = f.ShowcaseForm(request.POST, prefix=slot)
    if form.is_valid():
        ids, unknown = [], []
        for sku in [s.strip() for s in form.cleaned_data["skus"].replace("\n", ",").split(",") if s.strip()]:
            pid = catalog.product_id_by_sku(sku, public_only=False)
            (ids if pid else unknown).append(pid or sku)
        if unknown:
            messages.error(request, f"Références inconnues : {', '.join(unknown)}.")
        else:
            run(
                request,
                content.set_showcase,
                success="Vitrine enregistrée.",
                slot=slot,
                mode=form.cleaned_data["mode"],
                product_ids=ids,
            )
    return redirect("backoffice:content")
