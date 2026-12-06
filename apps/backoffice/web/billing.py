"""Gestion de la facturation (SPEC §10.3 `/gestion/factures/`, `reglements/`, `exports-comptables/`)."""

from __future__ import annotations

import csv
from datetime import date, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

from django.contrib import messages
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from apps.backoffice import forms_sales as f
from apps.backoffice.web.helpers import (
    EXPORT_LIMIT,
    export_filename,
    paginate,
    query_without,
    require,
    run,
    wants_xlsx,
)
from apps.backoffice.web.sales import or_404
from apps.billing import api as billing
from apps.core import spreadsheets, time
from apps.core.errors import GateNotDecided

VIEW = "billing.view_billing"
TABS = [
    ("backoffice:invoices", "Factures et avoirs"),
    ("backoffice:payments", "Règlements"),
    ("backoffice:accounting_exports", "Exports comptables"),
]


@require_GET
def invoice_list(request: HttpRequest) -> HttpResponse:
    require(request.user, VIEW)
    status, kind, q = request.GET.get("statut", ""), request.GET.get("type", ""), request.GET.get("q", "")
    if wants_xlsx(request):
        return _invoices_xlsx(billing.invoices(status=status, kind=kind, query=q, limit=EXPORT_LIMIT))
    context = {
        "tabs": TABS,
        "page": paginate(request, billing.invoices(status=status, kind=kind, query=q)),
        "status": status,
        "kind": kind,
        "q": q,
        "statuses": [("", "Tous"), *billing.choice_sets()["invoice_status"]],
        "kinds": [("", "Tous"), *billing.choice_sets()["invoice_kind"]],
        "base_query": query_without(request, "page"),
        "problems": billing.issuance_problems(),
    }
    return render(request, "backoffice/billing/invoices.html", context)


def _invoices_xlsx(items) -> HttpResponse:
    """Les avoirs sont exportés en montants négatifs, pour que les sommes du tableur soient justes."""
    header = [
        "numero", "type", "statut", "client", "commande", "date_emission", "echeance",
        "total_ht", "remises", "tva", "total_ttc", "acomptes_deduits", "reste_du",
        "facture_d_origine", "motif",
    ]  # fmt: skip
    rows = []
    for i in items:
        sign = -1 if i.kind == "CREDIT_NOTE" else 1
        rows.append(
            [
                i.number or "Brouillon",
                i.kind_label,
                i.status_label,
                i.customer_name,
                i.order_number,
                i.issue_date,
                i.due_date,
                sign * i.subtotal,
                sign * i.discount_total,
                sign * i.tax_total,
                sign * i.total,
                i.deducted_deposits,
                i.outstanding,
                i.credited_invoice_number,
                i.reason,
            ]  # fmt: skip
        )
    return spreadsheets.xlsx_response(export_filename("factures"), [("Factures et avoirs", header, rows)])


@require_GET
def invoice_detail(request: HttpRequest, invoice_id: UUID) -> HttpResponse:
    require(request.user, VIEW)
    invoice = or_404(billing.invoice, invoice_id)
    context = {
        "tabs": TABS,
        "active": "backoffice:invoices",
        "invoice": invoice,
        "history": billing.invoice_history(invoice_id),
        "problems": billing.issuance_problems() if invoice.is_draft else [],
        "credit_notes": [
            x for x in billing.invoices(order_id=invoice.order_id) if x.credited_invoice_id == invoice.id
        ],
    }
    return render(request, "backoffice/billing/invoice_detail.html", context)


@require_POST
def invoice_action(request: HttpRequest, invoice_id: UUID, action: str) -> HttpResponse:
    if action == "emettre":
        require(request.user, "billing.issue_invoice")
        try:
            run(
                request,
                billing.issue_invoice,
                success="Document émis : numéro attribué, PDF scellé.",
                invoice_id=invoice_id,
            )
        except GateNotDecided as exc:
            messages.error(request, f"Émission bloquée : décision {exc.code} à trancher dans les paramètres.")
    elif action == "abandonner":
        require(request.user, "billing.prepare_invoice")
        run(
            request,
            billing.discard_invoice,
            success="Brouillon abandonné.",
            invoice_id=invoice_id,
            reason=request.POST.get("reason", ""),
        )
    elif action == "avoir":
        require(request.user, "billing.prepare_invoice")
        invoice = billing.invoice(invoice_id)
        quantities = None
        if request.POST.get("scope") == "partial":
            quantities = {
                x.id: q for x in invoice.lines if (q := int(request.POST.get(f"c-{x.id}", "0") or 0)) > 0
            }
        note, ok = run(
            request,
            billing.prepare_credit_note,
            success="Avoir préparé en brouillon.",
            invoice_id=invoice_id,
            reason=request.POST.get("reason", ""),
            quantities=quantities,
        )
        if ok:
            return redirect("backoffice:invoice", invoice_id=note.pk)
    else:
        raise Http404
    return redirect("backoffice:invoice", invoice_id=invoice_id)


@require_GET
def invoice_pdf(request: HttpRequest, invoice_id: UUID) -> HttpResponse:
    from apps.core.files import signed_private_url

    require(request.user, VIEW)
    stored = or_404(billing.invoice_pdf, invoice_id)
    if stored is None:
        raise Http404
    return redirect(signed_private_url(stored))


@require_GET
def payment_list(request: HttpRequest) -> HttpResponse:
    require(request.user, VIEW)
    method = request.GET.get("moyen", "")
    if wants_xlsx(request):
        return _payments_xlsx(billing.payments(method=method, limit=EXPORT_LIMIT))
    context = {
        "tabs": TABS,
        "page": paginate(request, billing.payments(method=method)),
        "method": method,
        "methods": [("", "Tous"), *billing.choice_sets()["methods"]],
        "base_query": query_without(request, "page"),
        "refunds": billing.refunds(limit=20),
        "refund_form": f.RefundForm(initial={"idempotency_key": uuid4().hex}),
    }
    return render(request, "backoffice/billing/payments.html", context)


def _payments_xlsx(items) -> HttpResponse:
    header = [
        "recu_le", "commande", "moyen", "reference", "montant", "rembourse", "affectations",
        "saisi_par", "contre_passation", "contre_passe", "motif",
    ]  # fmt: skip
    rows = [
        [
            p.received_at,
            p.order_number,
            p.method_label,
            p.reference,
            p.amount,
            p.refunded,
            ", ".join(f"{n} ({a})" for n, a in p.allocations),
            p.recorded_by,
            "oui" if p.is_reversal else "",
            "oui" if p.reversed else "",
            p.reason,
        ]  # fmt: skip
        for p in items
    ]
    return spreadsheets.xlsx_response(export_filename("reglements"), [("Règlements", header, rows)])


@require_POST
def payment_action(request: HttpRequest, payment_id: UUID, action: str) -> HttpResponse:
    if action == "contre-passer":
        require(request.user, "billing.reverse_payment")
        run(
            request,
            billing.reverse_payment,
            success="Règlement contre-passé.",
            payment_id=payment_id,
            reason=request.POST.get("reason", ""),
        )
    elif action == "rembourser":
        require(request.user, "billing.refund_payment")
        form = f.RefundForm(request.POST)
        if form.is_valid():
            run(
                request,
                billing.refund_payment,
                success="Remboursement enregistré.",
                payment_id=payment_id,
                **form.cleaned_data,
            )
        else:
            messages.error(request, "Montant, moyen et motif sont obligatoires.")
    else:
        raise Http404
    if request.POST.get("retour") == "commande":
        return redirect("backoffice:order", order_id=billing.payment(payment_id).order_id)
    return redirect("backoffice:payments")


JOURNAL_AMOUNTS = {"Total HT", "TVA", "Total TTC", "Acomptes déduits", "Montant"}


def _typed(header, rows) -> list[list]:
    """Le CSV comptable porte des textes (« 12,50 », « 2026-12-05 ») ; Excel reçoit nombres et dates."""
    amounts = {i for i, name in enumerate(header) if name in JOURNAL_AMOUNTS}
    dates = {i for i, name in enumerate(header) if name == "Date"}
    typed = []
    for row in rows:
        cells = list(row)
        for i in amounts:
            if cells[i]:
                cells[i] = Decimal(cells[i].replace(",", "."))
        for i in dates:
            if cells[i]:
                cells[i] = date.fromisoformat(cells[i])
        typed.append(cells)
    return typed


def _csv_safe(header, rows) -> list[list]:
    """Textes libres (client, référence, motif) neutralisés ; montants et dates gardés tels quels."""
    kept = {i for i, name in enumerate(header) if name in JOURNAL_AMOUNTS or name == "Date"}
    return [[c if i in kept else spreadsheets.csv_text(c) for i, c in enumerate(row)] for row in rows]


@require_http_methods(["GET"])
def accounting_exports(request: HttpRequest) -> HttpResponse:
    """BIL-13 : journal des ventes et journal des encaissements par période, en CSV (« ; ») ou en Excel."""
    require(request.user, "billing.export_accounting")
    today = time.business_date()
    first = today.replace(day=1)
    form = f.PeriodForm(request.GET or None, initial={"start": first, "end": today})
    journal = request.GET.get("journal", "")
    if journal and form.is_valid():
        start, end = form.cleaned_data["start"], form.cleaned_data["end"]
        if journal == "ventes":
            header, rows = billing.SALES_JOURNAL_HEADER, billing.sales_journal(start, end)
        elif journal == "encaissements":
            header, rows = billing.CASH_JOURNAL_HEADER, billing.cash_journal(start, end)
        else:
            raise Http404
        if request.GET.get("format") == "xlsx":
            return spreadsheets.xlsx_response(
                f"journal-{journal}-{start}-{end}.xlsx",
                [(f"Journal {journal}", header, _typed(header, rows))],
            )
        response = HttpResponse(content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = f'attachment; filename="journal-{journal}-{start}-{end}.csv"'
        response.write("﻿")  # BOM : ouverture correcte dans un tableur
        writer = csv.writer(response, delimiter=";")
        writer.writerow(header)
        writer.writerows(_csv_safe(header, rows))
        return response
    previous_end = first - timedelta(days=1)
    context = {
        "tabs": TABS,
        "form": form,
        "previous": (previous_end.replace(day=1), previous_end),
        "current": (first, today),
    }
    return render(request, "backoffice/billing/exports.html", context)
