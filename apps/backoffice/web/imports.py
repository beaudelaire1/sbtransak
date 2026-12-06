"""Écran d'import Excel ou CSV (D-21) : modèle à télécharger, simulation, puis import réel du même fichier."""

from __future__ import annotations

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.http import HttpRequest, HttpResponse
from django.shortcuts import render
from django.views.decorators.http import require_http_methods

from apps.backoffice import imports
from apps.backoffice.web.helpers import ctx
from apps.core import spreadsheets, time

KINDS = {
    "parts": ("Pièces", ("catalog.change_product",), imports.PART_COLUMNS),
    "prices": ("Prix en masse", ("catalog.manage_prices",), imports.PRICE_COLUMNS),
    "clients": ("Clients", ("crm.manage_leads",), imports.CLIENT_COLUMNS),
}
TEMPLATE_NAMES = {"parts": "modele-pieces", "prices": "prix-actuels", "clients": "modele-clients"}


def _allowed(user) -> list[str]:
    return [k for k, (_, perms, _) in KINDS.items() if all(user.has_perm(p) for p in perms)]


@require_http_methods(["GET", "POST"])
def import_data(request: HttpRequest) -> HttpResponse:
    allowed = _allowed(request.user)
    if not allowed:
        raise PermissionDenied
    kind = request.POST.get("kind") or request.GET.get("type") or allowed[0]
    if kind not in allowed:
        raise PermissionDenied
    if request.method == "GET" and request.GET.get("modele"):
        return spreadsheets.xlsx_response(
            f"{TEMPLATE_NAMES[kind]}-{time.business_date()}.xlsx", imports.template_sheets(kind)
        )
    report, status = None, 200
    if request.method == "POST":
        upload = request.FILES.get("file")
        if upload is None:
            messages.error(request, "Choisissez un fichier Excel (.xlsx) ou CSV.")
            status = 422
        elif upload.size > spreadsheets.MAX_BYTES:  # contrôlé avant toute lecture en mémoire
            messages.error(request, "Fichier trop volumineux (5 Mo au plus).")
            status = 422
        else:
            dry_run = request.POST.get("mode") != "import"
            try:
                report = imports.run_import(ctx(request), kind, upload.read(), dry_run=dry_run)
            except imports.ImportFileError as exc:
                messages.error(request, str(exc))
                status = 422
            else:
                if not dry_run:
                    messages.success(
                        request,
                        f"Import terminé : {report.created} créé(s), {report.updated} mis à jour, "
                        f"{report.existing} inchangé(s) ou déjà présent(s), {report.errors} erreur(s).",
                    )
    context = {
        "kind": kind,
        "kinds": [(k, KINDS[k][0]) for k in allowed],
        "columns": KINDS[kind][2],
        "required": imports.REQUIRED[kind],
        "report": report,
    }
    return render(request, "backoffice/import.html", context, status=status)
