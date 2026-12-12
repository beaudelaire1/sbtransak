"""`get_pdp_client()` : seul point d'entrée vers un adaptateur de plateforme."""

from __future__ import annotations

from apps.core.errors import IntegrationNotConfigured
from apps.einvoicing.pdp.base import PDPClient
from apps.einvoicing.settings import PROVIDERS, pdp_provider, pdp_settings


def get_pdp_client(provider: str | None = None) -> PDPClient:
    """Client de la plateforme configurée. Sans plateforme, `IntegrationNotConfigured` (rien n'est simulé)."""
    name = (provider or pdp_provider()).strip().lower()
    if not name:
        raise IntegrationNotConfigured("Aucune plateforme de facturation électronique configurée.")
    if name not in PROVIDERS:
        raise IntegrationNotConfigured(f"Plateforme de facturation électronique inconnue : {name}.")
    cfg = pdp_settings()
    sandbox = bool(cfg.get("SANDBOX", True))
    if name == "b2brouter":
        from apps.einvoicing.pdp.b2brouter import DEFAULT_API_VERSION, B2BrouterClient

        return B2BrouterClient(
            sandbox=sandbox,
            api_version=cfg.get("API_VERSION") or DEFAULT_API_VERSION,
            base_url=cfg.get("BASE_URL") or None,
        )
    from apps.einvoicing.pdp.iopole import IopoleClient

    return IopoleClient(sandbox=sandbox)
