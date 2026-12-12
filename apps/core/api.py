"""Façade publique du module `core`.

`core` est la couche de fondation : les autres modules peuvent aussi importer
ses sous-modules techniques (`core.usecase`, `core.money`, `core.fsm`,
`core.events`, `core.time`, `core.errors`, `core.models.base`).
Cette façade expose les fonctions métier : verrous, paramètres, séquences, audit.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any

from apps.core import gates, selectors, settings_store
from apps.core.domain.tax_rates import validate_tax_parameters
from apps.core.sequences import next_number
from apps.core.services.decide_gate import decide_gate, reopen_gate
from apps.core.services.record_access import record_access
from apps.core.services.requeue_event import requeue_event
from apps.core.services.update_business_settings import EDITABLE_FIELDS, update_business_settings
from apps.core.services.update_tax_rates import update_tax_rates

require_gate = gates.require
is_gate_decided = gates.is_decided


@dataclass(frozen=True, slots=True)
class BusinessInfo:
    trade_name: str
    legal_name: str
    tagline: str
    area: str
    phones: tuple[str, ...]
    public_email: str
    address: str
    opening_hours: str
    inquiry_recipients: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class GateView:
    code: str
    subject: str
    question: str
    default_behaviour: str
    status: str
    status_label: str
    decision: str
    decided_by: str
    decided_at: datetime | None
    version: int
    settings_driven: bool = False


def business_info() -> BusinessInfo:
    s = settings_store.load()
    address = ", ".join(p for p in [s.address_line, f"{s.postal_code} {s.city}".strip()] if p)
    return BusinessInfo(
        trade_name=s.trade_name,
        legal_name=s.legal_name,
        tagline=s.tagline,
        area=s.area,
        phones=tuple(s.phones),
        public_email=s.public_email,
        address=address,
        opening_hours=s.opening_hours,
        inquiry_recipients=tuple(s.inquiry_recipients),
    )


@dataclass(frozen=True, slots=True)
class OperatingSettings:
    business_hours_start: int
    business_hours_end: int
    business_days: tuple[int, ...]
    inquiry_escalation_hours: int
    inquiry_auto_assign: bool
    sold_vehicle_visible_days: int


def operating_settings() -> OperatingSettings:
    s = settings_store.load()
    return OperatingSettings(
        business_hours_start=s.business_hours_start,
        business_hours_end=s.business_hours_end,
        business_days=tuple(s.business_days or (0, 1, 2, 3, 4, 5)),
        inquiry_escalation_hours=s.inquiry_escalation_hours,
        inquiry_auto_assign=s.inquiry_auto_assign,
        sold_vehicle_visible_days=s.sold_vehicle_visible_days,
    )


@dataclass(frozen=True, slots=True)
class SalesSettings:
    quote_validity_days: int
    online_allocation_hours: int
    max_discount_percent: Decimal
    payment_methods: tuple[str, ...]
    cash_limit_resident: Decimal
    cash_limit_non_resident: Decimal
    invoice_prefix: str
    deposit_prefix: str
    credit_note_prefix: str
    payment_terms: str
    payment_due_days: int
    late_penalty_text: str
    tax_exemption_text: str
    legal_guarantee_text: str


def sales_settings() -> SalesSettings:
    s = settings_store.load()
    return SalesSettings(
        quote_validity_days=s.quote_validity_days,
        online_allocation_hours=s.online_allocation_hours,
        max_discount_percent=s.max_discount_percent,
        payment_methods=tuple(s.payment_methods or ()),
        cash_limit_resident=s.cash_limit_resident,
        cash_limit_non_resident=s.cash_limit_non_resident,
        invoice_prefix=s.invoice_prefix,
        deposit_prefix=s.deposit_prefix,
        credit_note_prefix=s.credit_note_prefix,
        payment_terms=s.payment_terms,
        payment_due_days=s.payment_due_days,
        late_penalty_text=s.late_penalty_text,
        tax_exemption_text=s.tax_exemption_text,
        legal_guarantee_text=s.legal_guarantee_text,
    )


def stored_file_content(file_id) -> tuple[bytes, str, str]:
    """Contenu d'un fichier stocké (pièce jointe d'un e-mail) : (octets, type MIME, nom d'origine)."""
    from apps.core.files import read_file
    from apps.core.models import StoredFile

    stored = StoredFile.objects.get(pk=file_id)
    return read_file(stored), stored.mime_type, stored.original_name


def seller_identity() -> dict:
    """Mentions du vendeur figées sur une facture (BIL-12)."""
    s = settings_store.load()
    return {
        "trade_name": s.trade_name,
        "legal_name": s.legal_name or s.trade_name,
        "siret": s.siret,
        "vat_number": s.vat_number,
        "address": [p for p in (s.address_line, f"{s.postal_code} {s.city}".strip()) if p],
        "phones": list(s.phones),
        "email": s.public_email,
    }


def business_settings_values() -> tuple[int, dict[str, Any]]:
    """Valeurs éditables et version courante, pour le formulaire de gestion."""
    from apps.core.models import BusinessSettings

    obj, _ = BusinessSettings.objects.get_or_create(singleton=True)
    return obj.version, {f: getattr(obj, f) for f in EDITABLE_FIELDS}


@dataclass(frozen=True, slots=True)
class TaxRatesView:
    """Taux de TVA (en %) réglés dans Paramètres › TVA, appliqués aux prochains chiffrages."""

    standard: Decimal
    reduced: Decimal
    exempt: Decimal
    version: int
    gate_decided: bool


def tax_rates() -> TaxRatesView:
    from apps.core.domain.gates import GateStatus
    from apps.core.domain.tax_rates import TAX_GATE, current_rates

    gate = selectors.decision_gates().get(code=TAX_GATE)
    rates = current_rates(gate.parameters)
    return TaxRatesView(
        standard=rates["STANDARD"],
        reduced=rates["REDUCED"],
        exempt=rates["EXEMPT"],
        version=gate.version,
        gate_decided=gate.status == GateStatus.DECIDED,
    )


def tax_parameters() -> dict[str, dict[str, str]]:
    """Taux de TVA enregistrés (paramètres de D-11), que le verrou soit tranché ou non."""
    from apps.core.domain.tax_rates import TAX_GATE, current_rates
    from apps.core.models import DecisionGate

    gate = DecisionGate.objects.only("parameters").get(code=TAX_GATE)
    return {"rates": {key: str(value) for key, value in current_rates(gate.parameters).items()}}


def list_gates() -> list[GateView]:
    return [_gate_view(g) for g in selectors.decision_gates()]


def get_gate(code: str) -> GateView:
    return _gate_view(selectors.decision_gates().get(code=code))


def pending_gate_count() -> int:
    from apps.core.domain.gates import SETTINGS_DRIVEN_GATES, GateStatus

    return (
        selectors.decision_gates()
        .filter(status=GateStatus.PENDING)
        .exclude(code__in=SETTINGS_DRIVEN_GATES)
        .count()
    )


def outbox_health() -> dict[str, int]:
    return selectors.outbox_health()


@dataclass(frozen=True, slots=True)
class OutboxEventView:
    id: str
    name: str
    occurred_at: datetime
    attempts: int
    available_at: datetime
    processed_at: datetime | None
    quarantined_at: datetime | None
    last_error: str


def outbox_events(*, state: str = "problems", limit: int = 100) -> list[OutboxEventView]:
    """`problems` : en quarantaine ou en échec ; `pending` : non traités ; `all` : les plus récents."""
    from apps.core.models import OutboxEvent

    qs = OutboxEvent.objects.order_by("-occurred_at")
    if state == "problems":
        qs = qs.filter(processed_at__isnull=True).exclude(attempts=0, quarantined_at__isnull=True)
    elif state == "pending":
        qs = qs.filter(processed_at__isnull=True, quarantined_at__isnull=True)
    return [
        OutboxEventView(
            id=str(e.pk),
            name=e.name,
            occurred_at=e.occurred_at,
            attempts=e.attempts,
            available_at=e.available_at,
            processed_at=e.processed_at,
            quarantined_at=e.quarantined_at,
            last_error=e.last_error,
        )
        for e in qs[:limit]
    ]


def task_stats() -> dict[str, int]:
    """Tâches django.tasks (backend PostgreSQL) par statut, sur les 7 derniers jours."""
    from datetime import timedelta

    from django.db.models import Count
    from django_tasks_db.models import DBTaskResult

    from apps.core import time

    rows = (
        DBTaskResult.objects.filter(enqueued_at__gte=time.now() - timedelta(days=7))
        .values("status")
        .annotate(n=Count("id"))
    )
    return {r["status"]: r["n"] for r in rows}


def failed_tasks(limit: int = 20) -> list[dict]:
    from django_tasks_db.models import DBTaskResult

    return list(
        DBTaskResult.objects.filter(status="FAILED")
        .order_by("-enqueued_at")
        .values("id", "task_path", "enqueued_at", "finished_at")[:limit]
    )


def system_checks() -> dict[str, bool | int]:
    """État technique affiché en supervision : base, migrations en attente, cache."""
    from django.core.cache import cache
    from django.db import DEFAULT_DB_ALIAS, connections
    from django.db.migrations.executor import MigrationExecutor

    connection = connections[DEFAULT_DB_ALIAS]
    executor = MigrationExecutor(connection)
    pending = len(executor.migration_plan(executor.loader.graph.leaf_nodes()))
    try:
        cache.set("core:ping", 1, 5)
        cache_ok = cache.get("core:ping") == 1
    except Exception:  # noqa: BLE001 — l'état est affiché, pas levé
        cache_ok = False
    return {"database": True, "pending_migrations": pending, "cache": cache_ok}


def operations_issues() -> list:
    """Anomalies d'exploitation en cours (ARCHITECTURE §8.5), telles que les voit le contrôle périodique."""
    from apps.core.operations import detect_issues

    return detect_issues()


@dataclass(frozen=True, slots=True)
class AuditView:
    at: datetime
    action: str
    actor: str
    entity_type: str
    entity_id: str
    changes: dict
    ip: str
    request_id: str


def audit_entries(**filters):
    """Itérable paginable d'entrées d'audit (les plus récentes d'abord). Filtres : voir selectors."""
    return _AuditList(selectors.audit_entries(**filters))


class _AuditList:
    def __init__(self, qs):
        self._qs = qs

    def count(self) -> int:
        return self._qs.count()

    def __len__(self) -> int:
        return self.count()

    def __getitem__(self, item):
        rows = self._qs[item]
        if isinstance(item, slice):
            return [_audit_view(e) for e in rows]
        return _audit_view(rows)


def _audit_view(e) -> AuditView:
    return AuditView(
        at=e.at,
        action=e.action,
        actor=e.actor.get_full_name() if e.actor else "Système",
        entity_type=e.entity_type,
        entity_id=e.entity_id,
        changes=e.changes,
        ip=e.ip or "",
        request_id=e.request_id,
    )


def _gate_view(g) -> GateView:
    from apps.core.domain.gates import SETTINGS_DRIVEN_GATES

    settings_driven = g.code in SETTINGS_DRIVEN_GATES
    return GateView(
        code=g.code,
        subject=g.subject,
        question=g.question,
        default_behaviour=SETTINGS_DRIVEN_GATES.get(g.code, g.default_behaviour),
        status=g.status,
        status_label="Réglée par la direction"
        if settings_driven and g.status != "DECIDED"
        else g.get_status_display(),
        decision=g.decision,
        decided_by=g.decided_by.get_full_name() if g.decided_by else "",
        decided_at=g.decided_at,
        version=g.version,
        settings_driven=settings_driven,
    )


__all__ = [
    "stored_file_content",
    "AuditView",
    "BusinessInfo",
    "GateView",
    "audit_entries",
    "outbox_health",
    "business_info",
    "business_settings_values",
    "decide_gate",
    "get_gate",
    "is_gate_decided",
    "list_gates",
    "next_number",
    "pending_gate_count",
    "record_access",
    "reopen_gate",
    "require_gate",
    "OutboxEventView",
    "failed_tasks",
    "OperatingSettings",
    "operating_settings",
    "operations_issues",
    "outbox_events",
    "requeue_event",
    "system_checks",
    "task_stats",
    "update_business_settings",
    "TaxRatesView",
    "tax_parameters",
    "tax_rates",
    "update_tax_rates",
    "validate_tax_parameters",
]
