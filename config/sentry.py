"""Suivi d'erreurs (ARCHITECTURE §8.5) : Sentry, activé seulement si SENTRY_DSN est renseigné.

Réglages prudents, parce que l'application manipule des données personnelles (clients, registre chiffré) :
- aucune donnée personnelle par défaut (adresse IP, cookies, utilisateur) ;
- aucun corps de requête (formulaires) ni variable locale des piles d'appel (valeurs déchiffrées) ;
- jetons des URL masqués comme dans le journal d'accès (apps/core/redaction.py).
Choisir un projet Sentry hébergé dans l'UE (DSN en `ingest.de.sentry.io`).

sentry-sdk reste en 2.x : la 3.0 (novembre 2026) rend la collecte plus large par défaut (corps de requête,
utilisateur) et change l'intégration de journalisation. Passage à étudier, avec relecture de ces réglages.
"""

from __future__ import annotations

from typing import Any

from apps.core.redaction import redact

# Les erreurs journalisées (alertes d'exploitation, outbox en quarantaine, tâches en échec) deviennent des
# événements Sentry : c'est le canal d'alerte de §8.5. Les avertissements restent de simples traces.
_EVENT_LEVEL = "ERROR"


def _scrub_request(request: dict[str, Any]) -> None:
    for key in ("url", "query_string"):
        if key in request:
            request[key] = redact(request[key])
    request.pop("data", None)
    request.pop("cookies", None)
    headers = request.get("headers")
    if isinstance(headers, dict):
        for name in list(headers):
            if name.lower() in {"referer", "cookie", "authorization", "x-forwarded-for", "x-real-ip"}:
                headers[name] = redact(headers[name]) if name.lower() == "referer" else "[Filtered]"


def before_send(event: dict[str, Any], hint: dict[str, Any] | None = None) -> dict[str, Any]:
    request = event.get("request")
    if isinstance(request, dict):
        _scrub_request(request)
    for crumb in (event.get("breadcrumbs") or {}).get("values", []):
        data = crumb.get("data")
        if isinstance(data, dict) and "url" in data:
            data["url"] = redact(data["url"])
        if "message" in crumb:
            crumb["message"] = redact(crumb["message"])
    logentry = event.get("logentry")
    if isinstance(logentry, dict):
        for key in ("message", "formatted"):
            if key in logentry:
                logentry[key] = redact(logentry[key])
        if isinstance(logentry.get("params"), list | tuple):
            logentry["params"] = [redact(p) for p in logentry["params"]]
    for exc in (event.get("exception") or {}).get("values", []):
        if "value" in exc:
            exc["value"] = redact(exc["value"])
    event.pop("user", None)
    return event


def init(*, dsn: str, environment: str, release: str | None, traces_sample_rate: float) -> bool:
    """Initialise Sentry. Retourne False (sans rien faire) quand le DSN est vide."""
    if not dsn:
        return False
    import logging

    import sentry_sdk
    from sentry_sdk.integrations.django import DjangoIntegration
    from sentry_sdk.integrations.logging import LoggingIntegration

    sentry_sdk.init(
        dsn=dsn,
        environment=environment,
        release=release or None,
        send_default_pii=False,
        include_local_variables=False,
        max_request_body_size="never",
        traces_sample_rate=traces_sample_rate,
        before_send=before_send,
        before_send_transaction=before_send,
        integrations=[
            DjangoIntegration(),
            LoggingIntegration(level=logging.INFO, event_level=getattr(logging, _EVENT_LEVEL)),
        ],
    )
    return True
