"""Accès à la gestion (ARCHITECTURE.md §5.10, niveau 2 ; SPEC IDN-05).

`/gestion/` exige un compte connecté, un profil collaborateur actif et une
double authentification active (activable seulement dans les 72 h qui suivent l'invitation).
Session collaborateur : 8 heures au plus depuis la première page de gestion, quelle que soit
l'activité, et expiration après 30 minutes d'inactivité, y compris sur les pages de compte.
À l'inverse, un collaborateur actif qui ouvre l'espace client (`/compte/`, hors pages
d'authentification) est renvoyé vers la gestion.
"""

from __future__ import annotations

import time

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import logout
from django.contrib.auth.views import redirect_to_login
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse

from apps.identity.api import can_enroll_mfa, has_mfa, is_active_staff
from apps.identity.models import StaffProfile

GESTION_PREFIX = "/gestion/"
ACTIVITY_KEY = "_gestion_last_activity"
STARTED_KEY = "_gestion_session_started"
ACCOUNT_PREFIX = "/compte/"
AUTH_PREFIX = "/compte/acces/"  # pages allauth (mot de passe, e-mails, 2FA), communes à tous les comptes
# Un collaborateur actif n'utilise jamais l'espace client : chaque page l'envoie vers son équivalent.
STAFF_EQUIVALENTS = {
    "/compte/securite/": "backoffice:security",
    "/compte/notifications/": "backoffice:notifications",
}


def _login_redirect(request: HttpRequest) -> HttpResponse:
    if getattr(request, "htmx", False):
        response = HttpResponse(status=401)
        response["HX-Redirect"] = f"{reverse('account_login')}?next={GESTION_PREFIX}"
        return response
    return redirect_to_login(request.get_full_path(), reverse("account_login"))


def _discard_messages(request: HttpRequest) -> None:
    """Une page de refus n'affiche pas « Connexion réussie » ou une autre notification en attente :
    elles sont marquées lues (jamais reportées) et le gabarit ne les montre pas (``hide_messages``)."""
    for _ in messages.get_messages(request):
        pass


def _not_staff(request: HttpRequest) -> HttpResponse:
    """403 explicite : un compte sans profil collaborateur actif (même superutilisateur Django)."""
    _discard_messages(request)
    if getattr(request, "htmx", False):
        return HttpResponse("Profil collaborateur actif requis.", status=403)
    context = {
        "inactive_profile": StaffProfile.objects.filter(user_id=request.user.pk, is_active=False).exists(),
        "debug_hint": settings.DEBUG,
        "hide_messages": True,
    }
    return render(request, "errors/gestion_denied.html", context, status=403)


def _enrollment_expired(request: HttpRequest) -> HttpResponse:
    """403 : délai d'activation de la 2FA dépassé ; seule une réinvitation rouvre l'accès."""
    _discard_messages(request)
    if getattr(request, "htmx", False):
        return HttpResponse("Double authentification non activée dans le délai.", status=403)
    return render(request, "errors/gestion_mfa_expired.html", {"hide_messages": True}, status=403)


class GestionAccessMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        if request.path.startswith(GESTION_PREFIX):
            denied = self.check(request)
            if denied is not None:
                return denied
        elif self.is_customer_area(request.path) and is_active_staff(request.user):
            return redirect(STAFF_EQUIVALENTS.get(request.path, "backoffice:dashboard"))
        elif request.path.startswith(AUTH_PREFIX) and self.session_expired(request):
            # Pages de compte (mot de passe, e-mails, 2FA) d'un collaborateur : mêmes délais qu'en gestion.
            logout(request)
            return _login_redirect(request)
        elif request.path.startswith(AUTH_PREFIX) and ACTIVITY_KEY in request.session:
            request.session[ACTIVITY_KEY] = time.time()
        return self.get_response(request)

    @staticmethod
    def session_expired(request: HttpRequest) -> bool:
        """Session collaborateur au-delà de 30 min d'inactivité ou de 8 h d'ancienneté."""
        if not request.user.is_authenticated:
            return False
        now = time.time()
        last = request.session.get(ACTIVITY_KEY)
        started = request.session.get(STARTED_KEY)
        if last is not None and now - last > settings.STAFF_IDLE_TIMEOUT:
            return True
        return started is not None and now - started > settings.STAFF_SESSION_MAX_AGE

    @staticmethod
    def is_customer_area(path: str) -> bool:
        return path.startswith(ACCOUNT_PREFIX) and not path.startswith(AUTH_PREFIX)

    def check(self, request: HttpRequest) -> HttpResponse | None:
        user = request.user
        if not user.is_authenticated:
            return _login_redirect(request)
        if self.session_expired(request):
            logout(request)
            return _login_redirect(request)
        now = time.time()
        if not is_active_staff(user):
            return _not_staff(request)
        if not has_mfa(user):
            if not can_enroll_mfa(user):
                return _enrollment_expired(request)
            return redirect(f"{reverse('mfa_activate_totp')}?next={GESTION_PREFIX}")
        started = request.session.setdefault(STARTED_KEY, now)  # plafond absolu de 8 h (ASVS 3.3.2)
        request.session[ACTIVITY_KEY] = now
        request.session.set_expiry(max(1, int(settings.STAFF_SESSION_MAX_AGE - (now - started))))
        return None
