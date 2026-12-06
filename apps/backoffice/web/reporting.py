"""Pilotage (SPEC §10.3 `/gestion/indicateurs/`, RPT-01 à RPT-06).

Indicateurs du §9.6 sur une période (jour, semaine, mois, année, personnalisée), comparés à la
période précédente ; export Excel ou CSV du tableau et de l'historique des instantanés quotidiens.
Les indicateurs financiers ne sont ni calculés ni exportés sans `reporting.view_financials`.
"""

from __future__ import annotations

import csv
from datetime import date, timedelta
from decimal import Decimal

from django.core.exceptions import PermissionDenied
from django.http import HttpRequest, HttpResponse
from django.shortcuts import render
from django.views.decorators.http import require_GET

from apps.core import spreadsheets, time
from apps.reporting import api as reporting

GROUPS = [
    (
        "Chiffre d'affaires et marge",
        ["ordered_revenue", "invoiced_revenue", "cash_in", "gross_margin", "margin_rate"],
    ),
    ("Ventes", ["sales_vehicle", "sales_part", "sales_mixed", "open_orders", "outstanding_payments"]),
    (
        "Commercial",
        [
            "pending_quotes",
            "quote_conversion",
            "inquiry_conversion",
            "first_response_hours",
            "vehicle_sale_days",
        ],
    ),
    (
        "Stock",
        [
            "vehicles_available",
            "vehicles_reserved",
            "parts_available",
            "parts_out_of_stock",
            "parts_below_minimum",
            "stock_value",
        ],
    ),
]
HISTORY_DAYS = 14
HISTORY_MAX_DAYS = 366


def _date(raw: str) -> date | None:
    try:
        return date.fromisoformat(raw)
    except TypeError, ValueError:
        return None


def _periods(request: HttpRequest, today: date):
    """(période, précédente, clé du préréglage, erreur)."""
    key = request.GET.get("periode") or "mois"
    if key == "perso":
        start, end = _date(request.GET.get("debut", "")), _date(request.GET.get("fin", ""))
        if start and end and start <= today:
            current, previous = reporting.custom(start, min(end, today))
            return current, previous, key, ""
        error = (
            "Indiquez une date de début et une date de fin valides (la période ne peut pas commencer demain)."
        )
        return *reporting.preset("mois", today), "mois", error
    if key not in reporting.PRESETS:
        key = "mois"
    return *reporting.preset(key, today), key, ""


def _csv_response(filename: str) -> tuple[HttpResponse, csv.writer]:
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    response.write("﻿")  # BOM : ouverture correcte dans un tableur
    return response, csv.writer(response, delimiter=";")


def _num(value: Decimal | None) -> str:
    return "" if value is None else str(value).replace(".", ",")


def _table_response(stem: str, sheet: str, header: list, rows: list, as_xlsx: bool) -> HttpResponse:
    if as_xlsx:
        return spreadsheets.xlsx_response(f"{stem}.xlsx", [(sheet, header, rows)])
    response, writer = _csv_response(f"{stem}.csv")
    writer.writerow(header)
    for row in rows:
        writer.writerow([_cell(v) for v in row])
    return response


def _cell(value) -> str:
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Decimal) or value is None:
        return _num(value)
    if isinstance(value, int | float):
        return str(value)
    return spreadsheets.csv_text(str(value))


@require_GET
def indicators(request: HttpRequest) -> HttpResponse:
    user = request.user
    if not reporting.can_view(user):
        raise PermissionDenied
    financials = reporting.can_view_financials(user)
    today = time.business_date()
    current, previous, key, error = _periods(request, today)
    values = reporting.dashboard(current, previous, financials=financials)
    allowed = [m.metric.key for m in values]
    export = request.GET.get("export", "")

    as_xlsx = request.GET.get("format") == "xlsx"
    if export == "tableau":
        header = [
            "Indicateur",
            "Unité",
            "Période",
            "Valeur",
            "Période précédente",
            "Valeur précédente",
            "Variation %",
        ]
        rows = [
            [
                m.metric.label,
                m.metric.unit,
                f"{current.start}/{current.end}",
                m.value,
                f"{previous.start}/{previous.end}",
                m.previous,
                m.change,
            ]
            for m in values
        ]
        return _table_response(
            f"indicateurs-{current.start}-{current.end}", "Indicateurs", header, rows, as_xlsx
        )
    if export == "historique":
        start = max(current.start, current.end - timedelta(days=HISTORY_MAX_DAYS - 1))
        header = ["Jour"] + [reporting.BY_KEY[k].label for k in allowed]
        rows = [
            [day] + [row.get(k) for k in allowed]
            for day, row in reporting.history(allowed, start, current.end)
        ]
        return _table_response(f"instantanes-{start}-{current.end}", "Instantanés", header, rows, as_xlsx)

    by_key = {m.metric.key: m for m in values}
    groups = [(title, [by_key[k] for k in keys if k in by_key]) for title, keys in GROUPS]
    history_keys = [
        k
        for k in ("invoiced_revenue", "cash_in", "gross_margin", "sales_vehicle", "sales_part", "stock_value")
        if k in by_key
    ]
    rows = reporting.history(history_keys, today - timedelta(days=HISTORY_DAYS), today)
    context = {
        "groups": [g for g in groups if g[1]],
        "current": current,
        "previous": previous,
        "preset": key,
        "presets": reporting.PRESETS,
        "error": error,
        "financials": financials,
        "popular": reporting.popular_parts(),
        "history_columns": [reporting.BY_KEY[k] for k in history_keys],
        "history": [
            (day, [reporting.format_value(reporting.BY_KEY[k].unit, row.get(k)) for k in history_keys])
            for day, row in rows
        ],
        "query": request.GET.urlencode(),
        "today": today,
    }
    return render(request, "backoffice/reporting/indicators.html", context, status=400 if error else 200)
