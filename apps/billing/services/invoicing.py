"""Factures, factures d'acompte et avoirs (SPEC §5.12, §7.7, §8.6, §9.1).

Les quantités facturables d'une ligne de commande : remises − retournées − facturées nettes des avoirs −
déjà en brouillon. Une facture partielle prend la part proportionnelle de la ligne ; la dernière part prend
le reste exact, pour que la somme des factures égale la commande au centime.
"""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
from uuid import UUID

from django.db import connection
from django.db.models import Q, Sum

from apps.billing.domain.states import InvoiceStatus
from apps.billing.events import InvoiceIssued
from apps.billing.models import Invoice, InvoiceLine
from apps.core import api as core
from apps.core import time
from apps.core.errors import BusinessRuleViolation
from apps.core.money import round_cents
from apps.core.sequences import next_number
from apps.core.usecase import UseCaseContext, use_case
from apps.einvoicing import api as einvoicing
from apps.parties import api as parties
from apps.sales import api as sales

ZERO = Decimal("0.00")
LIVE = ("DRAFT", "ISSUED")


def lock_order(order_id: UUID) -> None:
    """Sérialise la facturation d'une commande (verrou consultatif de transaction)."""
    with connection.cursor() as cur:
        cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", [f"billing.order:{order_id}"])


def _line_sums(order_id: UUID, statuses=LIVE) -> dict[UUID, dict[str, Decimal | int]]:
    """Par ligne de commande : quantités et montants facturés, avoirs déduits."""
    out: dict[UUID, dict] = {}
    rows = (
        InvoiceLine.objects.filter(
            invoice__order_id=order_id, invoice__status__in=statuses, order_line__isnull=False
        )
        .values("order_line_id", "invoice__kind")
        .annotate(q=Sum("quantity"), n=Sum("line_net"), t=Sum("line_tax"))
    )
    for r in rows:
        sign = -1 if r["invoice__kind"] == Invoice.Kind.CREDIT_NOTE else 1
        d = out.setdefault(r["order_line_id"], {"qty": 0, "net": ZERO, "tax": ZERO})
        d["qty"] += sign * r["q"]
        d["net"] += sign * r["n"]
        d["tax"] += sign * r["t"]
    return out


def invoiced_quantities(order_id: UUID) -> dict[UUID, int]:
    return {k: v["qty"] for k, v in _line_sums(order_id, statuses=("ISSUED",)).items()}


def invoiceable(order) -> dict[UUID, int]:
    engaged = _line_sums(order.id)
    return {
        line.id: max(line.delivered - line.returned - engaged.get(line.id, {}).get("qty", 0), 0)
        for line in order.lines
    }


def _part(line, qty: int, done: dict) -> tuple[Decimal, Decimal]:
    """Montants (net, taxe) de `qty` unités de la ligne de commande."""
    if done.get("qty", 0) + qty >= line.quantity:
        return line.net - done.get("net", ZERO), line.tax - done.get("tax", ZERO)
    return round_cents(line.net * qty / line.quantity), round_cents(line.tax * qty / line.quantity)


def _refresh_totals(invoice: Invoice) -> None:
    lines = list(invoice.lines.all())
    invoice.subtotal = sum((round_cents(x.unit_price * x.quantity) for x in lines), ZERO)
    invoice.discount_total = sum((x.discount_amount for x in lines), ZERO)
    invoice.tax_total = sum((x.line_tax for x in lines), ZERO)
    invoice.total = sum((x.line_total for x in lines), ZERO)
    invoice.save(update_fields=["subtotal", "discount_total", "tax_total", "total", "updated_at"])


@use_case(permission="billing.prepare_invoice", audit="billing.invoice.prepare")
def prepare_invoice(
    ctx: UseCaseContext, *, order_id: UUID, quantities: dict[UUID, int] | None = None
) -> Invoice:
    """BIL-01 : facture sur tout ou partie des lignes remises."""
    lock_order(order_id)
    order = sales.order(order_id)
    if order.status not in ("CONFIRMED", "COMPLETED"):
        raise BusinessRuleViolation("order_status", "Seule une commande confirmée se facture.")
    available = invoiceable(order)
    wanted = quantities if quantities is not None else available
    wanted = {k: v for k, v in wanted.items() if v and v > 0}
    if not wanted:
        raise BusinessRuleViolation("nothing_to_invoice", "Aucune quantité remise à facturer.")
    done = _line_sums(order_id)
    invoice = Invoice.objects.create(
        kind=Invoice.Kind.INVOICE, order_id=order_id, customer_id=order.customer_id, created_by=ctx.actor
    )
    for position, line in enumerate(order.lines):
        qty = wanted.get(line.id, 0)
        if not qty:
            continue
        if qty > available.get(line.id, 0):
            raise BusinessRuleViolation(
                "over_invoice", f"« {line.description} » : {available.get(line.id, 0)} au plus à facturer."
            )
        net, tax = _part(line, qty, done.get(line.id, {}))
        discount = round_cents(line.discount_amount * qty / line.quantity)
        InvoiceLine.objects.create(
            invoice=invoice,
            order_line_id=line.id,
            description_snapshot=line.description,
            sku_snapshot=line.sku,
            quantity=qty,
            unit_price=line.unit_price,
            discount_amount=discount,
            tax_rate=line.tax_rate,
            line_net=net,
            line_tax=tax,
            line_total=net + tax,
            position=position,
        )
    _refresh_totals(invoice)
    return invoice


def deposits_balance(order_id: UUID) -> Decimal:
    """Acomptes facturés (émis), nets de leurs avoirs."""
    deposits = Invoice.objects.filter(order_id=order_id, kind="DEPOSIT", status="ISSUED").aggregate(
        s=Sum("total")
    )["s"]
    credited = Invoice.objects.filter(
        order_id=order_id, kind="CREDIT_NOTE", status="ISSUED", credited_invoice__kind="DEPOSIT"
    ).aggregate(s=Sum("total"))["s"]
    return (deposits or ZERO) - (credited or ZERO)


@use_case(permission="billing.prepare_invoice", audit="billing.deposit.prepare")
def prepare_deposit(ctx: UseCaseContext, *, order_id: UUID, amount: Decimal, label: str = "") -> Invoice:
    """BIL-05 : un acompte encaissé donne lieu à une facture d'acompte, déduite de la facture finale."""
    lock_order(order_id)
    order = sales.order(order_id)
    if order.status != "CONFIRMED":
        raise BusinessRuleViolation("order_status", "Un acompte porte sur une commande confirmée.")
    amount = round_cents(amount)
    if amount <= 0:
        raise BusinessRuleViolation("amount", "Montant d'acompte invalide.", field="amount")
    open_deposits = (
        Invoice.objects.filter(order_id=order_id, kind="DEPOSIT", status__in=LIVE).aggregate(s=Sum("total"))[
            "s"
        ]
        or ZERO
    )
    invoiced = (
        Invoice.objects.filter(order_id=order_id, kind="INVOICE", status__in=LIVE).aggregate(s=Sum("total"))[
            "s"
        ]
        or ZERO
    )
    ceiling = order.total - open_deposits - invoiced
    if amount > ceiling:
        raise BusinessRuleViolation(
            "amount", f"L'acompte dépasse le reste à facturer ({ceiling} €).", field="amount"
        )
    rate = (
        order.lines[0].tax_rate
        if order.lines and len({x.tax_rate for x in order.lines}) == 1
        else Decimal("0")
    )
    net = round_cents(amount * 100 / (100 + rate))
    invoice = Invoice.objects.create(
        kind=Invoice.Kind.DEPOSIT, order_id=order_id, customer_id=order.customer_id, created_by=ctx.actor
    )
    InvoiceLine.objects.create(
        invoice=invoice,
        description_snapshot=(label.strip() or f"Acompte sur la commande {order.number}")[:300],
        quantity=1,
        unit_price=net,
        tax_rate=rate,
        line_net=net,
        line_tax=amount - net,
        line_total=amount,
    )
    _refresh_totals(invoice)
    return invoice


def credited_quantities(invoice: Invoice) -> dict[UUID, tuple[int, Decimal, Decimal]]:
    rows = (
        InvoiceLine.objects.filter(
            credited_line__invoice=invoice, invoice__kind="CREDIT_NOTE", invoice__status__in=LIVE
        )
        .values("credited_line_id")
        .annotate(q=Sum("quantity"), n=Sum("line_net"), t=Sum("line_tax"))
    )
    return {r["credited_line_id"]: (r["q"], r["n"], r["t"]) for r in rows}


def creditable_total(invoice: Invoice) -> Decimal:
    credited = Invoice.objects.filter(credited_invoice=invoice, status__in=LIVE).aggregate(s=Sum("total"))[
        "s"
    ]
    return invoice.total - (credited or ZERO)


@use_case(permission="billing.prepare_invoice", audit="billing.credit_note.prepare")
def prepare_credit_note(
    ctx: UseCaseContext,
    *,
    invoice_id: UUID,
    reason: str,
    quantities: dict[UUID, int] | None = None,
    source_return_id: UUID | None = None,
) -> Invoice:
    """BIL-04, BR-52 : avoir total ou partiel, plafonné au montant restant à créditer."""
    if not reason.strip():
        raise BusinessRuleViolation("reason", "Indiquez le motif de l'avoir.", field="reason")
    return _draft_credit_note(
        ctx, invoice_id=invoice_id, reason=reason, quantities=quantities, source_return_id=source_return_id
    )


def _draft_credit_note(
    ctx: UseCaseContext,
    *,
    invoice_id: UUID,
    reason: str,
    quantities: dict[UUID, int] | None,
    source_return_id: UUID | None,
) -> Invoice:
    original = Invoice.objects.get(pk=invoice_id)
    lock_order(original.order_id)
    original = Invoice.objects.select_for_update().get(pk=invoice_id)
    if original.status != InvoiceStatus.ISSUED or original.kind == Invoice.Kind.CREDIT_NOTE:
        raise BusinessRuleViolation(
            "not_creditable", "Seule une facture émise peut faire l'objet d'un avoir."
        )
    done = credited_quantities(original)
    lines = list(original.lines.all())
    wanted = (
        quantities
        if quantities is not None
        else {x.pk: x.quantity - done.get(x.pk, (0, 0, 0))[0] for x in lines}
    )
    wanted = {k: v for k, v in wanted.items() if v and v > 0}
    if not wanted:
        raise BusinessRuleViolation("nothing_to_credit", "Rien à créditer sur cette facture.")
    note = Invoice.objects.create(
        kind=Invoice.Kind.CREDIT_NOTE,
        order_id=original.order_id,
        customer_id=original.customer_id,
        credited_invoice=original,
        reason=reason.strip()[:300],
        source_return_id=source_return_id,
        created_by=ctx.actor,
    )
    for position, line in enumerate(lines):
        qty = wanted.get(line.pk, 0)
        if not qty:
            continue
        q_done, n_done, t_done = done.get(line.pk, (0, ZERO, ZERO))
        if qty > line.quantity - q_done:
            raise BusinessRuleViolation(
                "over_credit",
                f"« {line.description_snapshot} » : {line.quantity - q_done} au plus à créditer.",
            )
        if q_done + qty >= line.quantity:
            net, tax = line.line_net - n_done, line.line_tax - t_done
        else:
            net, tax = (
                round_cents(line.line_net * qty / line.quantity),
                round_cents(line.line_tax * qty / line.quantity),
            )
        InvoiceLine.objects.create(
            invoice=note,
            order_line_id=line.order_line_id,
            credited_line=line,
            description_snapshot=line.description_snapshot,
            sku_snapshot=line.sku_snapshot,
            quantity=qty,
            unit_price=line.unit_price,
            discount_amount=round_cents(line.discount_amount * qty / line.quantity),
            tax_rate=line.tax_rate,
            line_net=net,
            line_tax=tax,
            line_total=net + tax,
            position=position,
        )
    _refresh_totals(note)
    if note.total > creditable_total(original) + note.total:
        raise BusinessRuleViolation("over_credit", "L'avoir dépasse le montant restant à créditer (BR-52).")
    return note


@use_case(public=True, audit="billing.credit_note.from_return")
def draft_credit_notes_for_return(
    ctx: UseCaseContext, *, return_id: UUID, return_number: str = ""
) -> list[Invoice]:
    """SAL-15 : retour reçu → avoir(s) en brouillon sur les factures émises des lignes retournées.

    Appelé uniquement par l'abonnement à `sales.return_received.v1` (contexte système). Les quantités
    déjà créditées sont déduites ; ce qui n'a pas été facturé n'appelle pas d'avoir. L'émission reste
    une décision humaine (`billing.issue_invoice`).
    """
    if Invoice.objects.filter(source_return_id=return_id).exists():
        return []
    remaining = dict(sales.return_lines(return_id))
    if not remaining:
        return []
    order_id = sales.return_order_id(return_id)
    lock_order(order_id)
    notes = []
    candidates = (
        Invoice.objects.filter(order_id=order_id, kind="INVOICE", status="ISSUED")
        .prefetch_related("lines")
        .order_by("-issued_at")
    )
    for invoice in candidates:
        done = credited_quantities(invoice)
        wanted: dict[UUID, int] = {}
        for line in invoice.lines.all():
            need = remaining.get(line.order_line_id, 0)
            free = line.quantity - done.get(line.pk, (0, 0, 0))[0]
            take = min(need, free)
            if take > 0:
                wanted[line.pk] = take
                remaining[line.order_line_id] = need - take
        if wanted:
            notes.append(
                _draft_credit_note(
                    ctx,
                    invoice_id=invoice.pk,
                    reason=f"Retour client {return_number}".strip(),
                    quantities=wanted,
                    source_return_id=return_id,
                )
            )
        if not any(remaining.values()):
            break
    return notes


def _prefix(kind: str) -> str:
    s = core.sales_settings()
    return {"INVOICE": s.invoice_prefix, "DEPOSIT": s.deposit_prefix, "CREDIT_NOTE": s.credit_note_prefix}[
        kind
    ]


def issuance_problems() -> list[str]:
    """Données indispensables à une facture valable (§7.7, BIL-12) : préfixes et identité du vendeur.

    La facturation ne dépend d'aucun verrou : la TVA et la numérotation sont réglées par la direction
    dans Paramètres (DECISIONS.md, « Facturation sans verrou D-11 / D-12 »).
    """
    where = "dans Paramètres › Entreprise"
    s = core.sales_settings()
    seller = core.seller_identity()
    checks = (
        (s.invoice_prefix, "le préfixe des factures (ex. FAC)"),
        (s.deposit_prefix, "le préfixe des factures d'acompte"),
        (s.credit_note_prefix, "le préfixe des avoirs (ex. AV)"),
        (seller["legal_name"], "la raison sociale"),
        (seller["siret"], "le SIRET"),
        (seller["address"], "l'adresse de l'entreprise"),
    )
    return [f"Renseignez {label} {where}." for value, label in checks if not value]


def _mentions(invoice: Invoice, customer: dict) -> str:
    s = core.sales_settings()
    parts = [s.payment_terms]
    if invoice.tax_total == 0:
        parts.append(s.tax_exemption_text)
    if customer.get("kind") == "ORGANIZATION":
        parts.append(s.late_penalty_text)
    elif invoice.kind == Invoice.Kind.INVOICE:
        parts.append(s.legal_guarantee_text)
    return "\n".join(p for p in parts if p)


DOC_LABELS = {"INVOICE": "Facture", "DEPOSIT": "Facture d'acompte", "CREDIT_NOTE": "Avoir"}


def pdf_context(invoice: Invoice, lines: list[InvoiceLine], order) -> dict:
    """Contexte du PDF figé : identités et mentions viennent des instantanés de la facture."""
    from apps.billing.domain.amount_words import amount_in_words
    from apps.billing.models import METHODS
    from apps.billing.services.payments import net_paid

    settings = core.sales_settings()
    due = invoice.total - invoice.deducted_deposits
    vat: dict[Decimal, dict[str, Decimal]] = {}
    for line in lines:
        bucket = vat.setdefault(line.tax_rate, {"rate": line.tax_rate, "base": ZERO, "tax": ZERO})
        bucket["base"] += line.line_net
        bucket["tax"] += line.line_tax
    is_credit = invoice.kind == Invoice.Kind.CREDIT_NOTE
    methods = dict(METHODS)
    return {
        "invoice": invoice,
        "lines": lines,
        "order": order,
        "doc_label": DOC_LABELS[invoice.kind],
        "is_credit": is_credit,
        "due": due,
        "net_total": invoice.subtotal - invoice.discount_total,
        "vat_breakdown": [vat[r] for r in sorted(vat, reverse=True)],
        "amount_words": amount_in_words(due),
        # « Réglée » : acompte (BIL-05 : il documente un acompte encaissé) ou commande soldée à l'émission.
        "settled": invoice.kind == Invoice.Kind.DEPOSIT
        or (not is_credit and net_paid(invoice.order_id) >= order.total),
        "payment_methods": [methods[m] for m in settings.payment_methods if m in methods],
        "tax_exemption_text": settings.tax_exemption_text,
        "business": core.business_info(),
        "settings": settings,
    }


TYPE_CODES = {"INVOICE": "380", "DEPOSIT": "386", "CREDIT_NOTE": "381"}


def _trade_party(snapshot: dict, *, seller: bool) -> einvoicing.TradeParty:
    name = snapshot.get("legal_name") if seller else (snapshot.get("company_name") or snapshot.get("name"))
    return einvoicing.TradeParty(
        name=name or "",
        trade_name=snapshot.get("trade_name", "") if seller else "",
        siret=snapshot.get("siret") or "",
        vat_number=snapshot.get("vat_number") or "",
        email=snapshot.get("email") or "",
        address=einvoicing.PostalAddress.from_lines(snapshot.get("address") or []),
    )


def einvoice_document(invoice: Invoice, lines: list[InvoiceLine], order) -> einvoicing.EInvoice:
    """Document figé transmis à `einvoicing` : instantanés de la facture, sans accès à nos modèles."""
    settings = core.sales_settings()
    credited = invoice.credited_invoice if invoice.credited_invoice_id else None
    return einvoicing.EInvoice(
        invoice_id=invoice.pk,
        number=invoice.number,
        type_code=TYPE_CODES[invoice.kind],
        issue_date=invoice.issue_date,
        due_date=None if invoice.kind == Invoice.Kind.CREDIT_NOTE else invoice.due_date,
        seller=_trade_party(invoice.seller_snapshot, seller=True),
        buyer=_trade_party(invoice.customer_snapshot, seller=False),
        lines=tuple(
            einvoicing.EInvoiceLine(
                description=line.description_snapshot,
                seller_reference=line.sku_snapshot,
                quantity=line.quantity,
                unit_price=line.unit_price,
                discount_amount=line.discount_amount,
                net_amount=line.line_net,
                tax_rate=line.tax_rate,
                tax_amount=line.line_tax,
            )
            for line in lines
        ),
        tax_total=invoice.tax_total,
        grand_total=invoice.total,
        prepaid_amount=invoice.deducted_deposits,
        payment_terms=settings.payment_terms,
        tax_exemption_text=settings.tax_exemption_text,
        notes=tuple(m for m in invoice.legal_mentions.splitlines() if m.strip()),
        order_reference=order.number,
        preceding_invoice_number=credited.number if credited else "",
        preceding_invoice_date=credited.issue_date if credited else None,
    )


@use_case(permission="billing.issue_invoice", audit="billing.invoice.issue")
def issue_invoice(ctx: UseCaseContext, *, invoice_id: UUID) -> Invoice:
    """BIL-02 : numéro continu, gel, PDF et empreinte SHA-256, en une seule transaction."""
    from apps.billing.services.payments import allocate_order
    from apps.core.files import CleanFile, store_file
    from apps.core.pdf import render_pdf

    problems = issuance_problems()
    if problems:
        raise BusinessRuleViolation("issuance_blocked", " ".join(problems))
    invoice = Invoice.objects.get(pk=invoice_id)
    lock_order(invoice.order_id)
    invoice = Invoice.objects.select_for_update().get(pk=invoice_id)
    if invoice.status != InvoiceStatus.DRAFT:
        raise BusinessRuleViolation("invoice_issued", "Cette facture n'est plus un brouillon.")
    lines = list(invoice.lines.all())
    if not lines:
        raise BusinessRuleViolation("invoice_empty", "Facture sans ligne.")
    if (
        invoice.kind == Invoice.Kind.CREDIT_NOTE
        and invoice.total > creditable_total(invoice.credited_invoice) + invoice.total
    ):
        raise BusinessRuleViolation("over_credit", "L'avoir dépasse le montant restant à créditer (BR-52).")
    if invoice.kind == Invoice.Kind.INVOICE:
        already = (
            Invoice.objects.filter(order_id=invoice.order_id, kind="INVOICE", status="ISSUED").aggregate(
                s=Sum("deducted_deposits")
            )["s"]
            or ZERO
        )
        invoice.deducted_deposits = max(
            min(deposits_balance(invoice.order_id) - already, invoice.total), ZERO
        )
    today = time.business_date()
    year = today.year
    invoice.number = f"{_prefix(invoice.kind)}-{year}-{next_number(f'invoice.{invoice.kind}', str(year)):05d}"
    invoice.issue_date = today
    invoice.due_date = today + timedelta(days=core.sales_settings().payment_due_days)
    invoice.seller_snapshot = core.seller_identity()
    invoice.customer_snapshot = parties.snapshot(invoice.customer_id)
    invoice.legal_mentions = _mentions(invoice, invoice.customer_snapshot)
    order = sales.order(invoice.order_id)
    rendered = render_pdf(
        "billing/pdf/invoice.html", pdf_context(invoice, lines, order), pdf_variant="pdf/a-3b"
    )
    # Factur-X : XML CII joint au PDF/A-3 AVANT l'empreinte. Une erreur annule toute l'émission
    # (transaction du cas d'utilisation) : aucun numéro consommé, aucune facture à moitié émise.
    document = einvoice_document(invoice, lines, order)
    try:
        facturx = einvoicing.build_facturx(rendered.content, document)
    except einvoicing.EInvoiceError as exc:
        raise BusinessRuleViolation("facturx_invalid", f"Facture électronique impossible : {exc}") from exc
    stored = store_file(
        CleanFile(content=facturx.pdf, mime_type="application/pdf", sha256=facturx.sha256),
        bucket="private",
        owner_module="billing",
        original_name=f"{invoice.number}.pdf",
        prefix="invoices",
    )
    invoice.pdf, invoice.pdf_sha256 = stored, facturx.sha256
    invoice.issued_at, invoice.issued_by = time.now(), ctx.actor
    invoice.save(
        update_fields=[
            "number", "issue_date", "due_date", "seller_snapshot", "customer_snapshot", "legal_mentions",
            "deducted_deposits", "pdf", "pdf_sha256", "issued_at", "issued_by", "updated_at",
        ]
    )  # fmt: skip
    invoice.transition_to(InvoiceStatus.ISSUED, ctx=ctx)
    einvoicing.register_issued(document, facturx, file_id=stored.pk, actor_id=getattr(ctx.actor, "pk", None))
    ctx.emit(
        InvoiceIssued(
            invoice_id=invoice.pk, number=invoice.number, kind=invoice.kind, order_id=invoice.order_id
        )
    )
    allocate_order(invoice.order_id)
    sales.refresh_completion(ctx, invoice.order_id)
    return invoice


@use_case(permission="billing.prepare_invoice", audit="billing.invoice.discard")
def discard_invoice(ctx: UseCaseContext, *, invoice_id: UUID, reason: str = "") -> Invoice:
    invoice = Invoice.objects.select_for_update().get(pk=invoice_id)
    invoice.transition_to(InvoiceStatus.DISCARDED, ctx=ctx, reason=reason.strip()[:300])
    return invoice


def cancellation_problems(order_id: UUID) -> list[str]:
    """SAL-12 : avant d'annuler une commande, solde remboursé et factures annulées par avoir."""
    from apps.billing.services.payments import net_paid

    problems = []
    paid = net_paid(order_id)
    if paid:
        problems.append(f"Remboursez d'abord les {paid} € encaissés.")
    for inv in Invoice.objects.filter(order_id=order_id, status="ISSUED").exclude(kind="CREDIT_NOTE"):
        if creditable_total(inv) > 0:
            problems.append(f"Émettez un avoir pour {inv.number}.")
    drafts = Invoice.objects.filter(order_id=order_id, status="DRAFT").count()
    if drafts:
        problems.append("Abandonnez les factures en brouillon.")
    return problems


def outstanding(invoice: Invoice) -> Decimal:
    """Reste dû d'une facture : total − acomptes déduits − avoirs émis − règlements affectés."""
    if invoice.kind == Invoice.Kind.CREDIT_NOTE:
        return ZERO
    credited = (
        Invoice.objects.filter(credited_invoice=invoice, status="ISSUED").aggregate(s=Sum("total"))["s"]
        or ZERO
    )
    allocated = invoice.allocations.aggregate(s=Sum("amount"))["s"] or ZERO
    return invoice.total - invoice.deducted_deposits - credited - allocated


def issued_for_order(order_id: UUID):
    return Invoice.objects.filter(order_id=order_id, status="ISSUED").filter(~Q(kind="CREDIT_NOTE"))
