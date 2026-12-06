"""Registre des objets mobiliers (SPEC §5.9, §10.3 `/gestion/registre/`).

Chaque consultation (liste, fiche avec identité, export) exige un motif et est tracée (REG-05).
Une erreur se corrige par une inscription rectificative liée, jamais par modification (REG-03).
"""

from __future__ import annotations

from uuid import UUID

from django.contrib import messages
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from apps.backoffice import forms_procurement as f
from apps.backoffice.web.helpers import ctx, paginate, require, run
from apps.core.errors import BusinessRuleViolation, IntegrationNotConfigured
from apps.core.pdf import render_pdf
from apps.registry import api as registry

VIEW = "registry.view_register"
RECORD = "registry.record_entry"


def _period(form) -> tuple:
    return form.cleaned_data.get("start"), form.cleaned_data.get("end")


@require_GET
def register_list(request: HttpRequest) -> HttpResponse:
    """La liste ne s'affiche qu'après saisie d'un motif ; chaque affichage est tracé."""
    require(request.user, VIEW)
    form = f.RegisterQueryForm(request.GET or None)
    page = None
    if request.GET and form.is_valid():
        d = form.cleaned_data
        registry.log_access(
            ctx(request), action=registry.Action.LIST, reason=d["reason"], period=_period(form), query=d["q"]
        )
        page = paginate(request, registry.entries(start=d["start"], end=d["end"], query=d["q"]))
    params = request.GET.copy()
    params.pop("page", None)
    context = {
        "form": form,
        "page": page,
        "base_query": params.urlencode(),
        "export_form": f.RegisterQueryForm(initial=form.cleaned_data if page is not None else None),
    }
    return render(request, "backoffice/registry/list.html", context)


@require_http_methods(["GET", "POST"])
def entry_detail(request: HttpRequest, entry_id: UUID) -> HttpResponse:
    """GET : inscription sans identité. POST avec motif : identité déchiffrée, consultation tracée."""
    require(request.user, VIEW)
    entry = registry.entry(entry_id)
    identity = None
    reason = request.POST.get("reason", "").strip()
    if request.method == "POST":
        try:
            registry.log_access(ctx(request), action=registry.Action.VIEW, reason=reason, entry_id=entry_id)
        except BusinessRuleViolation as exc:
            messages.error(request, exc.message)
        else:
            identity = registry.entry_identity(entry_id)
    rectify_form = None
    if request.user.has_perm(RECORD):
        rectify_form = f.RectifyForm(
            initial={
                "description": entry.description,
                "identification": entry.identification,
                "price": entry.price,
                "payment_method": entry.payment_method,
            }
        )
    context = {"entry": entry, "identity": identity, "reason": reason, "rectify_form": rectify_form}
    response = render(request, "backoffice/registry/entry.html", context)
    response["Cache-Control"] = "no-store"  # l'identité déchiffrée ne reste pas dans un cache
    return response


@require_POST
def entry_rectify(request: HttpRequest, entry_id: UUID) -> HttpResponse:
    require(request.user, RECORD)
    require(request.user, VIEW)
    form = f.RectifyForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Motif, désignation, identification, prix et règlement sont obligatoires.")
        return redirect("backoffice:register_entry", entry_id=entry_id)
    entry, ok = run(request, registry.rectify_entry, entry_id=entry_id, **form.cleaned_data)
    if ok:
        messages.success(request, f"Inscription rectificative n° {entry.number} enregistrée.")
        return redirect("backoffice:register_entry", entry_id=entry.pk)
    return redirect("backoffice:register_entry", entry_id=entry_id)


@require_POST
def register_export(request: HttpRequest) -> HttpResponse:
    """Export PDF (réquisition, contrôle) : identités incluses, export tracé avec son motif."""
    require(request.user, VIEW)
    form = f.RegisterQueryForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Indiquez le motif de l'export.")
        return redirect("backoffice:register")
    d = form.cleaned_data
    entries = registry.entries(start=d["start"], end=d["end"], query=d["q"], limit=100_000)
    try:
        registry.log_access(
            ctx(request),
            action=registry.Action.EXPORT,
            reason=d["reason"],
            period=_period(form),
            query=d["q"],
        )
        who = registry.identities(e.id for e in entries)
        pdf = render_pdf(
            "registry/pdf/register.html",
            {"rows": [(e, who[e.id]) for e in entries], "start": d["start"], "end": d["end"]},
        )
    except IntegrationNotConfigured as exc:
        messages.error(request, exc.message if hasattr(exc, "message") else str(exc))
        return redirect("backoffice:register")
    response = HttpResponse(pdf.content, content_type="application/pdf")
    response["Content-Disposition"] = 'attachment; filename="registre-objets-mobiliers.pdf"'
    response["Cache-Control"] = "no-store"
    return response


@require_GET
def access_log(request: HttpRequest) -> HttpResponse:
    require(request.user, VIEW)
    return render(
        request,
        "backoffice/registry/access.html",
        {"page": paginate(request, registry.access_log(limit=2000))},
    )
