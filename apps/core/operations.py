"""Contrôles d'exploitation périodiques (ARCHITECTURE.md §8.5).

Exécutés directement par le conteneur `scheduler`, et non par le worker :
si le worker est arrêté, l'anomalie est tout de même journalisée en ERROR
(donc remontée au suivi d'erreurs). L'alerte aux super administrateurs
(e-mail et notification interne) passe par l'outbox, une fois par heure au plus
pour un même constat.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import timedelta

from django.db import transaction

from apps.core import time

logger = logging.getLogger(__name__)

OPS_ALERT_EVENT = "core.ops_alert.v1"
OUTBOX_LAG = timedelta(minutes=5)  # §8.5 : événement non traité depuis plus de 5 minutes
FAILED_TASKS_WINDOW = timedelta(hours=1)


@dataclass(frozen=True, slots=True)
class OpsIssue:
    code: str
    label: str
    count: int


def detect_issues() -> list[OpsIssue]:
    from django_tasks_db.models import DBTaskResult

    from apps.core.models import OutboxEvent

    now = time.now()
    issues = []
    lagging = OutboxEvent.objects.filter(
        processed_at__isnull=True, quarantined_at__isnull=True, available_at__lt=now - OUTBOX_LAG
    ).count()
    if lagging:
        issues.append(OpsIssue("outbox_lag", "Événements en attente depuis plus de 5 minutes", lagging))
    quarantined = OutboxEvent.objects.filter(quarantined_at__isnull=False, processed_at__isnull=True).count()
    if quarantined:
        issues.append(OpsIssue("outbox_quarantine", "Événements en quarantaine", quarantined))
    failed = DBTaskResult.objects.filter(status="FAILED", finished_at__gte=now - FAILED_TASKS_WINDOW).count()
    if failed:
        issues.append(OpsIssue("tasks_failed", "Tâches en échec sur la dernière heure", failed))
    issues.extend(_probe_issues())
    return issues


def _probe_issues() -> list[OpsIssue]:
    """Sondes des modules métier (réglage OPS_PROBES) : `core` ne les importe jamais directement (R3)."""
    from django.conf import settings
    from django.utils.module_loading import import_string

    found = []
    for path in getattr(settings, "OPS_PROBES", []):
        try:
            found.extend(OpsIssue(code, label, count) for code, label, count in import_string(path)())
        except Exception:  # noqa: BLE001 — une sonde défaillante est elle-même une anomalie
            logger.exception("Échec de la sonde d'exploitation %s", path)
            found.append(OpsIssue("probe_failed", f"Sonde d'exploitation en échec : {path}", 1))
    return found


def check_operations() -> list[OpsIssue]:
    """Détecte les anomalies, les journalise et émet au plus une alerte par heure et par constat."""
    from apps.core.models import OutboxEvent

    issues = detect_issues()
    if not issues:
        return []
    for issue in issues:
        logger.error("Alerte d'exploitation %s : %s (%s)", issue.code, issue.label, issue.count)
    now = time.now()
    bucket = now.strftime("%Y-%m-%dT%H")
    signature = ",".join(sorted(i.code for i in issues))
    with transaction.atomic():
        already = OutboxEvent.objects.filter(
            name=OPS_ALERT_EVENT, payload__bucket=bucket, payload__signature=signature
        ).exists()
        if not already:
            OutboxEvent.objects.create(
                name=OPS_ALERT_EVENT,
                occurred_at=now,
                available_at=now,
                payload={
                    "bucket": bucket,
                    "signature": signature,
                    "issues": [{"code": i.code, "label": i.label, "count": i.count} for i in issues],
                },
            )
    return issues
