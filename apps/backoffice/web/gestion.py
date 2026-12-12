"""Gestion (SPEC §10.3). Lot 0 : tableau de bord, paramètres et verrous, demandes, audit.

L'accès à /gestion/ (profil actif + double authentification) est contrôlé par
`identity.middleware.GestionAccessMiddleware`. Chaque vue vérifie ensuite sa permission.
"""

from uuid import UUID

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import permission_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from apps.backoffice.forms import (
    AuditFilterForm,
    BusinessSettingsForm,
    GateDecisionForm,
    StaffInviteForm,
    StaffRolesForm,
    TaxRatesForm,
)
from apps.billing import api as billing
from apps.content import api as content
from apps.core import api as core
from apps.core import time
from apps.core.errors import BusinessRuleViolation
from apps.core.usecase import UseCaseContext
from apps.crm import api as crm
from apps.identity import api as identity
from apps.inventory import api as inventory
from apps.notifications import api as notifications
from apps.procurement import api as procurement
from apps.reporting import api as reporting
from apps.sales import api as sales


@require_GET
def security(request: HttpRequest) -> HttpResponse:
    """« Mon compte et sécurité » du collaborateur, sans passer par l'espace client."""
    context = {
        "overview": identity.security_overview(request.user),
        "roles": identity.roles_of(request.user),
        "session_hours": settings.STAFF_SESSION_MAX_AGE // 3600,
        "idle_minutes": settings.STAFF_IDLE_TIMEOUT // 60,
    }
    return render(request, "backoffice/security.html", context)


@require_GET
def dashboard(request: HttpRequest) -> HttpResponse:
    user = request.user
    inquiries = crm.inquiries_for(user, limit=200) if crm.can_view_inquiries(user) else None
    ops = user.has_perm("core.view_operations")
    context = {
        "roles": identity.roles_of(user),
        "pending_gates": core.pending_gate_count(),
        "can_decide": user.has_perm("core.decide_gate"),
        "inquiries": inquiries[:8] if inquiries is not None else None,
        "new_inquiries": sum(1 for i in inquiries if i.status == "NEW") if inquiries is not None else None,
        "notifications": notifications.notifications_for(user.pk, limit=5),
        "outbox": core.outbox_health() if ops else None,
        "issues": core.operations_issues() if ops else [],
        "emails": notifications.email_stats() if ops else None,
        "staff_count": len(identity.staff_members()) if user.has_perm("identity.view_users") else None,
        "activity": core.audit_entries()[:8] if user.has_perm("core.view_audit_log") else None,
        "unassigned": crm.unassigned_inquiries_count(user) if inquiries is not None else None,
        "escalated": crm.escalated_inquiries_count(user) if inquiries is not None else None,
        "follow_ups": crm.follow_ups_due_today(user) if user.has_perm("crm.view_lead") else None,
        "open_leads_value": crm.open_leads_value(user) if user.has_perm("crm.view_lead") else None,
        "low_stock": inventory.low_stock(limit=50) if user.has_perm("inventory.view_stock") else None,
        "purchasing": (procurement.open_orders_count(), procurement.draft_receipts_count())
        if user.has_perm("procurement.view_procurement")
        else None,
        "selling": sales.open_counts() if user.has_perm("sales.view_sales") else None,
        "billing": billing.dashboard_counts() if user.has_perm("billing.view_billing") else None,
        "kpi": _month_kpi(user),
        "unpublished_legal": [dict(content.LegalKind.choices)[k] for k in content.unpublished_legal_kinds()]
        if content.can_manage(user)
        else None,
    }
    return render(request, "backoffice/dashboard.html", context)


def _month_kpi(user):
    """Carte « Pilotage » : CA facturé et encaissé du mois en cours (RPT-06), lien vers les indicateurs."""
    if not reporting.can_view(user):
        return None
    if not reporting.can_view_financials(user):
        return {}
    current, _ = reporting.preset("mois", time.business_date())
    since, until = current.bounds()
    return {
        "invoiced": billing.invoiced_figures(current.start, current.end)["invoiced"],
        "cash_in": billing.cash_in(since, until),
    }


def _can_open_settings(user) -> bool:
    return user.has_perm("core.decide_gate") or user.has_perm("core.manage_settings")


@require_GET
def settings_page(request: HttpRequest) -> HttpResponse:
    if not _can_open_settings(request.user):
        raise PermissionDenied
    return render(request, "backoffice/settings.html", _settings_context(request))


def _settings_context(request: HttpRequest, *, tax_form: TaxRatesForm | None = None) -> dict:
    version, values = core.business_settings_values()
    tax = core.tax_rates()
    return {
        "gates": core.list_gates(),
        "settings_form": BusinessSettingsForm(initial={**values, "version": version}),
        "can_manage_settings": request.user.has_perm("core.manage_settings"),
        "can_decide": request.user.has_perm("core.decide_gate"),
        "tax": tax,
        "tax_exemption_text": values["tax_exemption_text"],
        "tax_form": tax_form
        or TaxRatesForm(initial={"standard": tax.standard, "reduced": tax.reduced, "version": tax.version}),
    }


@require_POST
@permission_required("core.manage_settings", raise_exception=True)
def settings_tax(request: HttpRequest) -> HttpResponse:
    """Taux de TVA (D-11) : enregistrés dans les paramètres du verrou, avant comme après la décision."""
    form = TaxRatesForm(request.POST)
    if form.is_valid():
        try:
            core.update_tax_rates(
                UseCaseContext.from_request(request),
                expected_version=form.cleaned_data["version"],
                standard=form.cleaned_data["standard"],
                reduced=form.cleaned_data["reduced"],
            )
        except BusinessRuleViolation as exc:
            field = {"STANDARD": "standard", "REDUCED": "reduced"}.get(exc.field or "")
            form.add_error(field, exc.message)
        else:
            messages.success(request, "Taux de TVA enregistrés. Ils s'appliquent aux prochains chiffrages.")
            return redirect(f"{reverse('backoffice:settings')}#tva")
    return render(request, "backoffice/settings.html", _settings_context(request, tax_form=form), status=422)


@require_POST
@permission_required("core.manage_settings", raise_exception=True)
def settings_update(request: HttpRequest) -> HttpResponse:
    form = BusinessSettingsForm(request.POST)
    status = 200
    if form.is_valid():
        values = {k: v for k, v in form.cleaned_data.items() if k != "version"}
        try:
            core.update_business_settings(
                UseCaseContext.from_request(request),
                expected_version=form.cleaned_data["version"],
                values=values,
            )
        except BusinessRuleViolation as exc:
            form.add_error(None, exc.message)
            status = 422
        else:
            version, values = core.business_settings_values()
            if not request.htmx:
                messages.success(request, "Paramètres enregistrés.")
                return redirect("backoffice:settings")
            form = BusinessSettingsForm(initial={**values, "version": version})
            return render(
                request,
                "backoffice/settings.html#settings-form",
                {"settings_form": form, "can_manage_settings": True, "saved": True},
            )
    else:
        status = 422
    template = "backoffice/settings.html#settings-form" if request.htmx else "backoffice/settings.html"
    return render(request, template, {"settings_form": form, "can_manage_settings": True}, status=status)


@require_POST
@permission_required("core.decide_gate", raise_exception=True)
def gate_decide(request: HttpRequest, code: str) -> HttpResponse:
    form = GateDecisionForm(request.POST)
    status = 200
    if form.is_valid():
        try:
            core.decide_gate(
                UseCaseContext.from_request(request),
                code=code,
                decision=form.cleaned_data["decision"],
                expected_version=form.cleaned_data["version"],
            )
        except BusinessRuleViolation as exc:
            form.add_error("decision" if exc.field == "decision" else None, exc.message)
            status = 422
    else:
        status = 422
    gate = core.get_gate(code)
    if not request.htmx:
        if status == 200:
            messages.success(request, f"Décision {code} enregistrée.")
        return redirect("backoffice:settings")
    return render(
        request,
        "backoffice/settings.html#gate-row",
        {"gate": gate, "form": form if status != 200 else None, "can_decide": True},
        status=status,
    )


@require_GET
@permission_required("core.view_audit_log", raise_exception=True)
def audit_log(request: HttpRequest) -> HttpResponse:
    form = AuditFilterForm(request.GET or None)
    filters = {}
    if form.is_valid():
        d = form.cleaned_data
        filters = {"q": d["q"], "actor_email": d["actor"], "since": d["since"], "until": d["until"]}
    page = Paginator(core.audit_entries(**filters), 50).get_page(request.GET.get("page"))
    query = request.GET.copy()
    query.pop("page", None)
    return render(request, "backoffice/audit.html", {"page": page, "form": form, "query": query.urlencode()})


# --- Notifications -------------------------------------------------------------------------------


@require_GET
def notification_list(request: HttpRequest) -> HttpResponse:
    items = notifications.notifications_for(request.user.pk, limit=100)
    return render(request, "backoffice/notifications.html", {"items": items})


@require_POST
def notification_read(request: HttpRequest, notification_id: UUID) -> HttpResponse:
    notifications.mark_read(user_id=request.user.pk, notification_id=notification_id)
    target = next(
        (n for n in notifications.notifications_for(request.user.pk, limit=200) if n.id == notification_id),
        None,
    )
    if target is None:
        raise Http404
    if request.htmx:
        response = render(request, "backoffice/notifications.html#notification-item", {"n": target})
        response["HX-Trigger"] = "notifications-changed"
        return response
    return redirect(target.link or "backoffice:notifications")


@require_POST
def notification_read_all(request: HttpRequest) -> HttpResponse:
    count = notifications.mark_all_read(user_id=request.user.pk)
    messages.success(request, f"{count} notification(s) marquée(s) comme lue(s).")
    return redirect("backoffice:notifications")


@require_GET
def notification_badge(request: HttpRequest) -> HttpResponse:
    return render(
        request,
        "layouts/gestion.html#bell",
        {"unread_notifications": notifications.unread_count(request.user.pk)},
    )


# --- Utilisateurs et rôles -----------------------------------------------------------------------


@require_GET
@permission_required("identity.view_users", raise_exception=True)
def staff_list(request: HttpRequest) -> HttpResponse:
    return render(
        request,
        "backoffice/staff_list.html",
        {
            "staff": identity.staff_members(),
            "can_manage": request.user.has_perm("identity.manage_users"),
            "invite_form": StaffInviteForm(),
        },
    )


@require_POST
@permission_required("identity.manage_users", raise_exception=True)
def staff_invite(request: HttpRequest) -> HttpResponse:
    form = StaffInviteForm(request.POST)
    if form.is_valid():
        d = form.cleaned_data
        try:
            identity.invite_staff(
                UseCaseContext.from_request(request),
                email=d["email"],
                first_name=d["first_name"],
                last_name=d["last_name"],
                employee_reference=d["employee_reference"],
                department=d["department"],
                roles=d["roles"],
            )
        except BusinessRuleViolation as exc:
            form.add_error(exc.field if exc.field in form.fields else None, exc.message)
        else:
            messages.success(request, f"Invitation envoyée à {d['email']}.")
            if request.htmx:
                response = HttpResponse(status=204)
                response["HX-Redirect"] = request.build_absolute_uri("/gestion/utilisateurs/")
                return response
            return redirect("backoffice:staff")
    template = "backoffice/staff_list.html#invite-form" if request.htmx else "backoffice/staff_list.html"
    context = {"invite_form": form, "can_manage": True, "staff": identity.staff_members()}
    return render(request, template, context, status=422)


def _staff_or_404(user_id: UUID):
    try:
        return identity.get_staff(user_id)
    except Exception as exc:  # noqa: BLE001 — objet hors périmètre : 404
        raise Http404 from exc


@require_http_methods(["GET", "POST"])
@permission_required("identity.view_users", raise_exception=True)
def staff_detail(request: HttpRequest, user_id: UUID) -> HttpResponse:
    member = _staff_or_404(user_id)
    form = StaffRolesForm(
        request.POST or None, initial={"roles": list(member.roles), "department": member.department}
    )
    status = 200
    if request.method == "POST":
        if not request.user.has_perm("identity.manage_users"):
            raise PermissionDenied
        if form.is_valid():
            try:
                identity.update_staff_roles(
                    UseCaseContext.from_request(request),
                    user_id=user_id,
                    roles=form.cleaned_data["roles"],
                    department=form.cleaned_data["department"],
                )
            except BusinessRuleViolation as exc:
                form.add_error(None, exc.message)
                status = 422
            else:
                messages.success(request, "Rôles mis à jour.")
                return redirect("backoffice:staff_detail", user_id=user_id)
        else:
            status = 422
    history = core.audit_entries(entity_type="identity.User", entity_id=str(user_id))[:30]
    return render(
        request,
        "backoffice/staff_detail.html",
        {
            "member": member,
            "form": form,
            "history": history,
            "can_manage": request.user.has_perm("identity.manage_users"),
        },
        status=status,
    )


@require_POST
@permission_required("identity.manage_users", raise_exception=True)
def staff_set_active(request: HttpRequest, user_id: UUID) -> HttpResponse:
    _staff_or_404(user_id)
    active = request.POST.get("active") == "1"
    try:
        identity.set_staff_active(UseCaseContext.from_request(request), user_id=user_id, active=active)
    except BusinessRuleViolation as exc:
        messages.error(request, exc.message)
    else:
        messages.success(
            request, "Compte réactivé." if active else "Compte désactivé : ses sessions sont fermées."
        )
    return redirect("backoffice:staff_detail", user_id=user_id)


@require_POST
@permission_required("identity.manage_users", raise_exception=True)
def staff_reinvite(request: HttpRequest, user_id: UUID) -> HttpResponse:
    member = _staff_or_404(user_id)
    try:
        identity.reinvite_staff(UseCaseContext.from_request(request), user_id=user_id)
    except BusinessRuleViolation as exc:
        messages.error(request, exc.message)
    else:
        messages.success(request, f"Nouvelle invitation envoyée à {member.email}.")
    return redirect("backoffice:staff_detail", user_id=user_id)


# --- Supervision ---------------------------------------------------------------------------------


@require_GET
@permission_required("core.view_operations", raise_exception=True)
def supervision(request: HttpRequest) -> HttpResponse:
    return render(
        request,
        "backoffice/supervision.html",
        {
            "checks": core.system_checks(),
            "issues": core.operations_issues(),
            "outbox": core.outbox_health(),
            "events": core.outbox_events(state="problems", limit=50),
            "tasks": core.task_stats(),
            "failed_tasks": core.failed_tasks(),
            "emails": notifications.email_stats(),
            "failed_emails": notifications.recent_emails(status="FAILED", limit=50),
            "recent_emails": notifications.recent_emails(limit=15),
        },
    )


@require_POST
@permission_required("core.requeue_event", raise_exception=True)
def supervision_requeue(request: HttpRequest, event_id: UUID) -> HttpResponse:
    try:
        core.requeue_event(UseCaseContext.from_request(request), event_id=event_id)
    except BusinessRuleViolation as exc:
        messages.error(request, exc.message)
    else:
        messages.success(request, "Événement relancé.")
    return redirect("backoffice:supervision")


@require_POST
@permission_required("notifications.resend_email", raise_exception=True)
def supervision_resend(request: HttpRequest, message_id: UUID) -> HttpResponse:
    try:
        notifications.resend_email(UseCaseContext.from_request(request), message_id=message_id)
    except BusinessRuleViolation as exc:
        messages.error(request, exc.message)
    else:
        messages.success(request, "E-mail remis en file d'envoi.")
    return redirect("backoffice:supervision")
