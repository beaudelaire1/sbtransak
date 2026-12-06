"""Gestion du CRM (SPEC §5.10, §10.3) : demandes, prospects, relances.

La visibilité (CRM-09) est appliquée par la façade `crm` : un objet hors périmètre lève
`DoesNotExist`, rendu en 404 par le middleware.
"""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from django.contrib import messages
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_GET, require_POST

from apps.backoffice import forms_crm as f
from apps.backoffice.web.helpers import paginate, query_without, require, run
from apps.catalog import api as catalog
from apps.crm import api as crm

FILTERS = [
    ("OPEN", "À traiter"),
    ("UNASSIGNED", "Non attribuées"),
    ("ESCALATED", "En retard"),
    ("CLOSED", "Closes"),
    ("", "Toutes"),
]


@require_GET
def inquiry_list(request: HttpRequest) -> HttpResponse:
    require(request.user, "crm.view_inquiry")
    status = request.GET.get("statut", "OPEN")
    mine = request.GET.get("miennes") == "1"
    q = request.GET.get("q", "").strip()
    items = crm.inquiries_for(request.user, status=status or None, mine=mine, query=q, limit=1000)
    context = {
        "page": paginate(request, items),
        "status": status,
        "filters": FILTERS,
        "mine": mine,
        "q": q,
        "base_query": query_without(request, "page"),
        "inquiries": items[:50],
    }
    return render(request, "backoffice/crm/inquiries.html", context)


@require_GET
def inquiry_detail(request: HttpRequest, inquiry_id: UUID) -> HttpResponse:
    require(request.user, "crm.view_inquiry")
    inquiry = crm.inquiry_for(request.user, inquiry_id)
    product = catalog.get_product(inquiry.product_id) if inquiry.product_id else None
    context = {
        "inquiry": inquiry,
        "product": product,
        "history": crm.inquiry_history(request.user, inquiry_id),
        "interactions": crm.interactions(user=request.user, inquiry_id=inquiry_id),
        "deadline": crm.inquiry_deadline(inquiry_id) if inquiry.status != "CLOSED" else None,
        "assign_form": f.AssignForm(initial={"user_id": str(inquiry.assigned_to_id or request.user.pk)}),
        "interaction_form": f.InteractionForm(),
        "close_form": f.CloseInquiryForm(),
        "lead_form": f.LeadForm(initial={"title": inquiry.subject}),
        "is_manager": crm.is_sales_manager(request.user),
    }
    return render(request, "backoffice/crm/inquiry_detail.html", context)


@require_POST
def inquiry_action(request: HttpRequest, inquiry_id: UUID, action: str) -> HttpResponse:
    require(request.user, "crm.change_inquiry")
    if action == "attribuer":
        form = f.AssignForm(request.POST)
        if form.is_valid():
            run(
                request,
                crm.assign_inquiry,
                success="Demande attribuée.",
                inquiry_id=inquiry_id,
                user_id=UUID(form.cleaned_data["user_id"]),
            )
    elif action == "prendre":
        run(
            request,
            crm.assign_inquiry,
            success="Demande prise en charge.",
            inquiry_id=inquiry_id,
            user_id=request.user.pk,
        )
    elif action == "interaction":
        form = f.InteractionForm(request.POST)
        if form.is_valid():
            d = form.cleaned_data
            run(
                request,
                crm.record_interaction,
                success="Interaction enregistrée.",
                inquiry_id=inquiry_id,
                kind=d["kind"],
                content=d["content"],
                occurred_at=d["occurred_at"],
            )
        else:
            messages.error(request, "Indiquez le type et le compte rendu de l'échange.")
    elif action == "clore":
        form = f.CloseInquiryForm(request.POST)
        if form.is_valid():
            run(
                request,
                crm.close_inquiry,
                success="Demande close.",
                inquiry_id=inquiry_id,
                **form.cleaned_data,
            )
    elif action == "convertir":
        form = f.LeadForm(request.POST)
        if form.is_valid():
            lead, ok = run(
                request,
                crm.convert_inquiry,
                success="Prospect créé à partir de la demande.",
                inquiry_id=inquiry_id,
                title=form.cleaned_data["title"],
                estimated_value=form.cleaned_data["estimated_value"],
            )
            if ok:
                return redirect("backoffice:lead_detail", lead_id=lead.pk)
    return redirect("backoffice:inquiry_detail", inquiry_id=inquiry_id)


@require_GET
def lead_list(request: HttpRequest) -> HttpResponse:
    require(request.user, "crm.view_lead")
    status = request.GET.get("statut", "OPEN")
    q = request.GET.get("q", "").strip()
    items = crm.leads_for(request.user, status=status or None, query=q, limit=1000)
    context = {
        "page": paginate(request, items),
        "status": status,
        "statuses": [("OPEN", "Ouverts"), ("WON", "Gagnés"), ("LOST", "Perdus"), ("", "Tous")],
        "q": q,
        "base_query": query_without(request, "page"),
        "open_value": crm.open_leads_value(request.user),
    }
    return render(request, "backoffice/crm/leads.html", context)


@require_GET
def lead_detail(request: HttpRequest, lead_id: UUID) -> HttpResponse:
    require(request.user, "crm.view_lead")
    lead = crm.lead_for(request.user, lead_id)
    context = {
        "lead": lead,
        "product": catalog.get_product(lead.product_id) if lead.product_id else None,
        "history": crm.lead_history(request.user, lead_id),
        "interactions": crm.interactions(user=request.user, lead_id=lead_id),
        "follow_ups": crm.follow_ups_for(request.user, todo_only=False, lead_id=lead_id),
        "edit_form": f.LeadForm(
            initial={
                "title": lead.title,
                "estimated_value": lead.estimated_value,
                "assigned_to_id": str(lead.assigned_to_id),
            }
        ),
        "interaction_form": f.InteractionForm(),
        "follow_up_form": f.FollowUpForm(),
        "is_manager": crm.is_sales_manager(request.user),
    }
    return render(request, "backoffice/crm/lead_detail.html", context)


@require_POST
def lead_action(request: HttpRequest, lead_id: UUID, action: str) -> HttpResponse:
    require(request.user, "crm.manage_leads")
    if action == "modifier":
        form = f.LeadForm(request.POST)
        if form.is_valid():
            d = form.cleaned_data
            current = crm.lead_for(request.user, lead_id)
            run(
                request,
                crm.update_lead,
                success="Prospect enregistré.",
                lead_id=lead_id,
                expected_version=int(request.POST.get("version", 0)),
                title=d["title"],
                estimated_value=d["estimated_value"],
                assigned_to_id=UUID(d["assigned_to_id"]) if d["assigned_to_id"] else current.assigned_to_id,
            )
    elif action == "interaction":
        form = f.InteractionForm(request.POST)
        if form.is_valid():
            d = form.cleaned_data
            run(
                request,
                crm.record_interaction,
                success="Interaction enregistrée.",
                lead_id=lead_id,
                kind=d["kind"],
                content=d["content"],
                occurred_at=d["occurred_at"],
            )
    elif action == "relance":
        form = f.FollowUpForm(request.POST)
        if form.is_valid():
            d = form.cleaned_data
            run(
                request,
                crm.schedule_follow_up,
                success="Relance planifiée.",
                lead_id=lead_id,
                due_at=d["due_at"],
                notes=d["notes"],
                assigned_to_id=UUID(d["assigned_to_id"]) if d["assigned_to_id"] else None,
            )
        else:
            messages.error(request, "Indiquez l'échéance de la relance.")
    elif action == "perdu":
        run(
            request,
            crm.lose_lead,
            success="Prospect clos comme perdu.",
            lead_id=lead_id,
            reason=request.POST.get("reason", ""),
        )
    elif action == "rouvrir":
        run(request, crm.reopen_lead, success="Prospect rouvert.", lead_id=lead_id)
    return redirect("backoffice:lead_detail", lead_id=lead_id)


@require_GET
def follow_up_list(request: HttpRequest) -> HttpResponse:
    require(request.user, "crm.view_lead")
    items = crm.follow_ups_for(request.user, todo_only=True, limit=300)
    return render(request, "backoffice/crm/follow_ups.html", {"items": items, "now": datetime.now()})


@require_POST
def follow_up_action(request: HttpRequest, follow_up_id: UUID, action: str) -> HttpResponse:
    require(request.user, "crm.manage_leads")
    if action == "faite":
        run(
            request,
            crm.complete_follow_up,
            success="Relance faite.",
            follow_up_id=follow_up_id,
            note=request.POST.get("note", ""),
        )
    elif action == "annuler":
        run(
            request,
            crm.cancel_follow_up,
            success="Relance annulée.",
            follow_up_id=follow_up_id,
            reason=request.POST.get("reason", ""),
        )
    target = request.POST.get("next", "")
    return redirect(target if target.startswith("/gestion/") else "backoffice:follow_ups")
