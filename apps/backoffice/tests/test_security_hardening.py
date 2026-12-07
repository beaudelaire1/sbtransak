"""Correctifs de l'audit de sécurité du 6 décembre 2026 (constats E1 à E3, M1 à M3, F2 à F12)."""

import time
from datetime import timedelta

import pytest
from django.core import mail
from django.test import RequestFactory
from django.urls import reverse

from apps.core import spreadsheets
from apps.core import time as core_time
from apps.core.usecase import client_ip
from apps.identity.middleware import ACTIVITY_KEY, STARTED_KEY
from apps.identity.models import StaffProfile, User
from conftest import PASSWORD, make_staff

pytestmark = pytest.mark.django_db


# --- E1, E2 : adresse du client derrière le proxy -------------------------------------------------


@pytest.mark.parametrize(
    ("trusted", "forwarded", "expected"),
    [
        (0, "6.6.6.6", "10.0.0.2"),  # sans proxy déclaré, l'en-tête est ignoré
        (1, "203.0.113.7", "203.0.113.7"),  # Traefik seul
        (1, "6.6.6.6, 203.0.113.7", "203.0.113.7"),  # valeur forgée par le client : ignorée
        (2, "6.6.6.6, 203.0.113.7, 198.51.100.1", "203.0.113.7"),  # CDN puis Traefik
        (1, "pas-une-ip", None),
    ],
)
def test_client_ip_reads_only_the_trusted_hop(settings, trusted, forwarded, expected):
    settings.TRUSTED_PROXY_COUNT = trusted
    request = RequestFactory().get("/", HTTP_X_FORWARDED_FOR=forwarded, REMOTE_ADDR="10.0.0.2")
    assert client_ip(request) == expected


def test_allauth_uses_the_same_proxy_setting():
    from django.conf import settings

    assert settings.ALLAUTH_TRUSTED_PROXY_COUNT == settings.TRUSTED_PROXY_COUNT


# --- E3 : accusés de réception ----------------------------------------------------------------


def _contact(client, email, message="Bonjour"):
    return client.post(
        reverse("storefront:contact"),
        {
            "first_name": "Spam",
            "last_name": "Bot",
            "email": email,
            "phone": "0694 12 34 56",
            "subject": "autre",
            "message": message,
            "consent": "on",
        },
    )


def test_acknowledgement_never_echoes_the_visitor_text(client, settings, django_capture_on_commit_callbacks):
    settings.TRUSTED_PROXY_COUNT = 1
    with django_capture_on_commit_callbacks(execute=True):
        _contact(client, "victime@example.test", message="Réglez l'acompte sur https://pirate.example")
    ack = [m for m in mail.outbox if m.to == ["victime@example.test"]]
    assert ack, "l'accusé de réception doit partir"
    assert "pirate.example" not in ack[0].body and "Spam" not in ack[0].body
    assert "pirate.example" not in ack[0].alternatives[0][0]


def test_acknowledgements_are_capped_per_address(client, settings, django_capture_on_commit_callbacks):
    settings.TRUSTED_PROXY_COUNT = 1
    for n in range(5):  # cinq adresses IP différentes : la limite par IP ne joue pas
        with django_capture_on_commit_callbacks(execute=True):
            client.post(
                reverse("storefront:contact"),
                {
                    "first_name": "A",
                    "last_name": "B",
                    "email": "cible@example.test",
                    "phone": "0694 12 34 56",
                    "subject": "autre",
                    "message": "x",
                    "consent": "on",
                },
                headers={"X-Forwarded-For": f"203.0.113.{n}"},
            )
    assert len([m for m in mail.outbox if m.to == ["cible@example.test"]]) == 3


# --- M1 : injection de formules en CSV -----------------------------------------------------------


@pytest.mark.parametrize("value", ["=1+1", "+33", "-cmd", "@SUM(A1)", "\tx", "\rx"])
def test_csv_text_neutralises_formula_prefixes(value):
    assert spreadsheets.csv_text(value) == "'" + value


def test_accounting_csv_keeps_amounts_and_neutralises_names():
    from apps.backoffice.web.billing import _csv_safe

    header = ["Date", "Client", "Montant", "Référence"]
    rows = [["2026-12-05", '=HYPERLINK("x")', "-12,50", "@ref"]]
    assert _csv_safe(header, rows) == [["2026-12-05", '\'=HYPERLINK("x")', "-12,50", "'@ref"]]


# --- M2 : délai d'activation de la double authentification --------------------------------------


def test_staff_without_mfa_is_locked_out_after_the_enrolment_window(client):
    staff = make_staff("nouveau@example.test", "COMMERCIAL", mfa=False)
    client.force_login(staff)
    assert client.get("/gestion/")["Location"].startswith(reverse("mfa_activate_totp"))
    StaffProfile.objects.filter(user=staff).update(
        mfa_enrollment_until=core_time.now() - timedelta(minutes=1)
    )
    response = client.get("/gestion/")
    assert response.status_code == 403 and "72 heures" in response.content.decode()


def test_reinvitation_reopens_the_window_and_resets_the_password(
    client, ctx_for, django_capture_on_commit_callbacks
):
    from apps.identity import api as identity

    admin = make_staff("sa@example.test", "SUPER_ADMIN")
    admin.is_superuser = True
    admin.save()
    staff = make_staff("retard@example.test", "COMMERCIAL", mfa=False)
    StaffProfile.objects.filter(user=staff).update(mfa_enrollment_until=core_time.now() - timedelta(days=1))
    with django_capture_on_commit_callbacks(execute=True):
        identity.reinvite_staff(ctx_for(User.objects.get(pk=admin.pk)), user_id=staff.pk)
    staff = User.objects.get(pk=staff.pk)
    assert not staff.has_usable_password() and not staff.check_password(PASSWORD)
    assert StaffProfile.objects.get(user=staff).mfa_enrollment_until > core_time.now()
    assert any(m.to == ["retard@example.test"] for m in mail.outbox)


def test_reinvitation_refused_once_mfa_is_active(ctx_for):
    from apps.core.errors import BusinessRuleViolation
    from apps.identity import api as identity

    admin = make_staff("sa2@example.test", "SUPER_ADMIN")
    admin.is_superuser = True
    admin.save()
    staff = make_staff("ok@example.test", "COMMERCIAL")
    with pytest.raises(BusinessRuleViolation):
        identity.reinvite_staff(ctx_for(User.objects.get(pk=admin.pk)), user_id=staff.pk)


# --- M3 : plafond absolu de 8 heures ------------------------------------------------------------


def test_staff_session_ends_after_eight_hours_even_when_active(client, commercial):
    client.force_login(commercial)
    assert client.get("/gestion/").status_code == 200
    session = client.session
    session[STARTED_KEY] = time.time() - 8 * 3600 - 60
    session[ACTIVITY_KEY] = time.time() - 60  # actif il y a une minute
    session.save()
    response = client.get("/gestion/")
    assert response.status_code == 302 and "_auth_user_id" not in client.session


def test_idle_timeout_also_applies_to_account_pages(client, commercial):
    client.force_login(commercial)
    client.get("/gestion/")
    session = client.session
    session[ACTIVITY_KEY] = time.time() - 31 * 60
    session.save()
    client.get("/compte/acces/password/change/")
    assert "_auth_user_id" not in client.session


# --- F2 : taille des requêtes -------------------------------------------------------------------


def test_oversized_request_is_refused_before_reading(client, settings):
    settings.MAX_REQUEST_BYTES = 1024
    response = client.post(reverse("storefront:contact"), {"message": "x" * 4096})
    assert response.status_code == 413


# --- F4 : JSON-LD ------------------------------------------------------------------------------


def test_jsonld_escapes_markup():
    from apps.storefront.web.catalogue import _jsonld

    out = _jsonld({"name": "</script><!--<script>&"})
    assert "<" not in out and ">" not in out and "&" not in out


# --- M4 : ressources des PDF ---------------------------------------------------------------------


def _static_uri(*parts):
    from django.conf import settings

    return (settings.BASE_DIR / "static").joinpath(*parts).as_uri()


@pytest.mark.parametrize(
    "url",
    [
        "file:///etc/passwd",
        "http://169.254.169.254/latest",
        "ftp://x/y",
        "file://serveur/partage/static/css/app.css",  # hôte distant (partage SMB sous Windows)
        "file:relatif/app.css",
    ],
)
def test_pdf_fetcher_refuses_anything_outside_static(url):
    pytest.importorskip("weasyprint")
    from apps.core.pdf import _static_only_fetcher

    with pytest.raises(ValueError):
        _static_only_fetcher().fetch(url)


def test_pdf_fetcher_refuses_traversal_out_of_static():
    pytest.importorskip("weasyprint")
    from apps.core.pdf import _static_only_fetcher

    with pytest.raises(ValueError):
        _static_only_fetcher().fetch(_static_uri("css") + "/../../config/settings/base.py")


def test_pdf_fetcher_serves_static_files():
    pytest.importorskip("weasyprint")
    from django.conf import settings

    from apps.core.pdf import _static_only_fetcher

    response = _static_only_fetcher().fetch((settings.BASE_DIR / "static" / "css" / "app.css").as_uri())
    assert response is not None


@pytest.mark.parametrize("variant", ["localhost", "fragment"])
def test_pdf_fetcher_accepts_equivalent_static_uris(variant):
    """`file://localhost/…` et un fragment désignent le même fichier local (chemins Windows compris)."""
    pytest.importorskip("weasyprint")
    from apps.core.pdf import _static_only_fetcher

    uri = _static_uri("css", "app.css")
    uri = uri.replace("file:///", "file://localhost/", 1) if variant == "localhost" else uri + "#x"
    assert _static_only_fetcher().fetch(uri) is not None


# --- F12 : rapports CSP -------------------------------------------------------------------------


def test_csp_report_is_accepted_and_policy_points_to_it(client):
    report = b'{"csp-report": {"violated-directive": "script-src", "blocked-uri": "https://x.test/a.js?t=1"}}'
    response = client.post("/securite/csp/", report, content_type="application/csp-report")
    assert response.status_code == 204
    assert "report-uri /securite/csp/" in client.get("/").headers["Content-Security-Policy"]
