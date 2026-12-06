"""Points de santé (ARCHITECTURE.md §8.5)."""

from django.db import DEFAULT_DB_ALIAS, connections
from django.db.migrations.executor import MigrationExecutor
from django.http import HttpRequest, JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST


@require_GET
@never_cache
def healthz(request: HttpRequest) -> JsonResponse:
    """Processus vivant."""
    return JsonResponse({"status": "ok"})


@require_GET
@never_cache
def readyz(request: HttpRequest) -> JsonResponse:
    """Base joignable et migrations appliquées."""
    try:
        connection = connections[DEFAULT_DB_ALIAS]
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
        executor = MigrationExecutor(connection)
        pending = executor.migration_plan(executor.loader.graph.leaf_nodes())
    except Exception:  # noqa: BLE001 — toute erreur rend le service non prêt
        return JsonResponse({"status": "unavailable", "database": False}, status=503)
    if pending:
        return JsonResponse({"status": "unavailable", "pending_migrations": len(pending)}, status=503)
    return JsonResponse({"status": "ok"})


@require_GET
def public_media(request: HttpRequest, path: str):
    """Photos publiques en stockage local (FILE_STORAGE=local). En S3, elles sont servies par le CDN."""
    from django.conf import settings
    from django.http import FileResponse, Http404

    if settings.FILE_STORAGE != "local" or ".." in path.split("/"):
        raise Http404
    from apps.core.files import _storage

    storage = _storage("public")
    if not storage.exists(path):
        raise Http404
    response = FileResponse(storage.open(path, "rb"))
    response["Cache-Control"] = "public, max-age=31536000, immutable"
    response["X-Content-Type-Options"] = "nosniff"
    return response


@require_GET
@never_cache
def private_file(request: HttpRequest, token: str):
    """Fichier privé derrière une URL signée de courte durée (ACC-03). La politique objet est
    vérifiée par la vue qui délivre l'URL."""
    import mimetypes

    from django.http import FileResponse, Http404

    from apps.core.files import _storage, resolve_private_token

    key = resolve_private_token(token)
    if not key:
        raise Http404
    storage = _storage("private")
    if not storage.exists(key):
        raise Http404
    response = FileResponse(storage.open(key, "rb"), content_type=mimetypes.guess_type(key)[0])
    response["Cache-Control"] = "private, no-store"
    response["X-Content-Type-Options"] = "nosniff"
    return response


CSP_REPORT_MAX_BYTES = 16 * 1024


@csrf_exempt
@require_POST
def csp_report(request: HttpRequest):
    """Violations de la politique CSP envoyées par les navigateurs (directive report-uri).

    Journalisées en avertissement, sans données personnelles (adresse de page sans paramètres). Corps
    plafonné et débit limité par adresse : un robot ne peut pas noyer les journaux.
    """
    import json
    import logging
    from urllib.parse import urlsplit

    from django.http import HttpResponse

    from apps.core import ratelimit
    from apps.core.usecase import client_ip

    if len(request.body) > CSP_REPORT_MAX_BYTES or not ratelimit.hit(
        f"csp:{client_ip(request)}", limit=30, window_seconds=60
    ):
        return HttpResponse(status=204)
    try:
        report = json.loads(request.body).get("csp-report", {})
    except ValueError, AttributeError:
        return HttpResponse(status=204)

    def _clean(url) -> str:
        parts = urlsplit(str(url or ""))
        return f"{parts.scheme}://{parts.netloc}{parts.path}"[:200] if parts.scheme else str(url or "")[:60]

    logging.getLogger("security.csp").warning(
        "Violation CSP : %s bloque %s sur %s",
        str(report.get("violated-directive") or report.get("effective-directive") or "?")[:80],
        _clean(report.get("blocked-uri")),
        _clean(report.get("document-uri")),
    )
    return HttpResponse(status=204)
