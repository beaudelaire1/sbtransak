"""Outils communs aux vues de gestion : contexte de cas d'usage, erreurs métier, pagination."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.http import HttpRequest

from apps.core.errors import BusinessRuleViolation
from apps.core.usecase import UseCaseContext


def ctx(request: HttpRequest) -> UseCaseContext:
    return UseCaseContext.from_request(request)


def run(
    request: HttpRequest, fn: Callable[..., Any], *, success: str = "", form=None, **kwargs
) -> tuple[Any, bool]:
    """Exécute un cas d'usage. Une règle métier violée devient un message (ou une erreur de formulaire)."""
    try:
        result = fn(ctx(request), **kwargs)
    except BusinessRuleViolation as exc:
        if form is not None:
            field = exc.field if exc.field in getattr(form, "fields", {}) else None
            form.add_error(field, exc.message)
        else:
            messages.error(request, exc.message)
        return None, False
    if success:
        messages.success(request, success)
    return result, True


def require(user, *perms: str) -> None:
    """Au moins une des permissions (vérification côté serveur, SPEC §14.1)."""
    if not any(user.has_perm(p) for p in perms):
        raise PermissionDenied


def paginate(request: HttpRequest, items, per_page: int = 50):
    return Paginator(items, per_page).get_page(request.GET.get("page") or 1)


def query_without(request: HttpRequest, *keys: str) -> str:
    params = request.GET.copy()
    for key in keys:
        params.pop(key, None)
    return params.urlencode()


EXPORT_LIMIT = 20000


def wants_xlsx(request: HttpRequest) -> bool:
    """`?export=xlsx` : la liste affichée (mêmes filtres) est renvoyée en classeur Excel."""
    return request.GET.get("export") == "xlsx"


def export_filename(prefix: str) -> str:
    from apps.core import time

    return f"{prefix}-{time.business_date()}.xlsx"
