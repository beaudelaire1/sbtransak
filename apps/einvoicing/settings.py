"""Réglages de la facturation électronique (`settings.INVOICING`, alimenté par l'environnement).

Aucun réglage n'est obligatoire : sans plateforme (`EINVOICING_PDP_PROVIDER` vide), les factures sont
émises en Factur-X et conservées, sans aucun appel réseau.
"""

from __future__ import annotations

from django.conf import settings

PROVIDERS = ("b2brouter", "iopole")


def invoicing_settings() -> dict:
    return getattr(settings, "INVOICING", None) or {}


def pdp_settings() -> dict:
    return invoicing_settings().get("PDP") or {}


def facturx_profile() -> str:
    return (invoicing_settings().get("FACTURX_PROFILE") or "EN16931").upper()


def pdp_provider() -> str:
    """Plateforme agréée configurée, ou "" (transmission désactivée)."""
    return (pdp_settings().get("PROVIDER") or "").strip().lower()
