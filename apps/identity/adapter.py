"""Adaptateur allauth : e-mails d'authentification à la charte et envoyés après validation."""

from __future__ import annotations

import re

from allauth.account.adapter import DefaultAccountAdapter
from django.conf import settings
from django.db import transaction
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils.html import escape

from apps.core import api as core
from apps.identity.api import is_active_staff

_URL = re.compile(r"(https?://\S+)")


def _paragraphs(text: str) -> tuple[list[str], str | None]:
    """Découpe le texte brut d'allauth en paragraphes HTML ; le premier lien devient le bouton."""
    cta = None
    blocks = []
    for raw in re.split(r"\n\s*\n", text.strip()):
        raw = raw.strip()
        if not raw or raw.startswith("L'équipe"):
            continue  # signature portée par le gabarit HTML
        match = _URL.search(raw)
        if match and cta is None and raw == match.group(1):
            cta = match.group(1)
            continue
        html = escape(raw).replace("\n", "<br>")
        html = _URL.sub(r'<a href="\1" style="color:#F0D384;word-break:break-all;">\1</a>', html)
        blocks.append(html)
    return blocks, cta


class AccountAdapter(DefaultAccountAdapter):
    CTA_LABELS = {
        "account/email/email_confirmation_signup": "Confirmer mon adresse",
        "account/email/email_confirmation": "Confirmer mon adresse",
        "account/email/password_reset_key": "Choisir un mot de passe",
    }

    def get_login_redirect_url(self, request) -> str:
        """Un collaborateur actif arrive dans la gestion, jamais dans l'espace client.

        Un `next` explicite (page demandée avant la connexion) reste prioritaire.
        """
        if is_active_staff(request.user):
            return reverse("backoffice:dashboard")
        return super().get_login_redirect_url(request)

    def get_password_change_redirect_url(self, request) -> str:
        if is_active_staff(request.user):
            return reverse("backoffice:security")
        return super().get_password_change_redirect_url(request)

    def get_from_email(self) -> str:
        return settings.DEFAULT_FROM_EMAIL

    def format_email_subject(self, subject: str) -> str:
        return f"{subject.strip()} · {core.business_info().trade_name}"

    def render_mail(self, template_prefix: str, email: str, context: dict, headers=None):
        business = core.business_info()
        context = {**context, "business": business, "site_url": settings.SITE_URL}
        msg = super().render_mail(template_prefix, email, context, headers=headers)
        if msg.alternatives:  # gabarit HTML dédié déjà fourni
            return msg
        paragraphs, cta = _paragraphs(msg.body)
        html = render_to_string(
            "emails/allauth.html",
            {
                **context,
                "subject": msg.subject.rsplit(" · ", 1)[0],
                "paragraphs": paragraphs,
                "cta_url": cta,
                "cta_label": self.CTA_LABELS.get(template_prefix, "Continuer"),
            },
        )
        msg.attach_alternative(html, "text/html")
        return msg

    def send_mail(self, template_prefix: str, email: str, context: dict) -> None:
        msg = self.render_mail(template_prefix, email, context)
        # Jamais d'envoi dans une transaction ouverte : l'e-mail part après validation.
        transaction.on_commit(msg.send)
