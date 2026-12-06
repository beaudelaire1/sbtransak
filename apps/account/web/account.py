"""Espace client (SPEC §10.2) : sécurité du compte et notifications."""

from django.contrib.auth.decorators import login_required
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_GET, require_POST

from apps.identity import api as identity
from apps.notifications import api as notifications


@login_required
def security(request: HttpRequest) -> HttpResponse:
    return render(request, "customer_account/security.html", {"has_mfa": identity.has_mfa(request.user)})


@login_required
@require_GET
def notifications_page(request: HttpRequest) -> HttpResponse:
    items = notifications.notifications_for(request.user.pk, limit=100)
    return render(request, "customer_account/notifications.html", {"items": items})


@login_required
@require_POST
def notifications_read_all(request: HttpRequest) -> HttpResponse:
    notifications.mark_all_read(user_id=request.user.pk)
    return redirect("account:notifications")
