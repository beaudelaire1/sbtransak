"""Planificateur : enfile les tâches périodiques (ARCHITECTURE.md §5.13).

Conteneur `scheduler`. Le conteneur `worker` exécute les tâches (`manage.py db_worker`).
Les tâches sont déclarées dans `settings.PERIODIC_TASKS` (chemin pointé, cadence) pour que
`core` n'importe aucun module de couche supérieure :

- un entier : intervalle en secondes ;
- « HH:MM » : une fois par jour, à partir de cette heure de Cayenne. La marque du jour est
  conservée dans le cache en base : un redémarrage ne relance pas une tâche déjà faite.
"""

from __future__ import annotations

import logging
import signal
import time as systime
from datetime import datetime

from django.conf import settings
from django.core.cache import cache
from django.core.management.base import BaseCommand
from django.utils.module_loading import import_string

from apps.core import time
from apps.core.operations import check_operations

logger = logging.getLogger(__name__)

# Contrôles exécutés dans le planificateur lui-même, pour rester actifs si le worker tombe.
INLINE_CHECKS = [(check_operations, 300)]


def load_schedule() -> list[tuple[object, int | str]]:
    out = []
    for path, cadence in settings.PERIODIC_TASKS:
        if isinstance(cadence, str):
            datetime.strptime(cadence, "%H:%M")  # validation au démarrage
        elif not isinstance(cadence, int) or cadence < 5:
            raise ValueError(f"Cadence invalide pour {path} : {cadence!r}")
        out.append((import_string(path), cadence))
    return out


def daily_due(name: str, at: str, now: datetime | None = None) -> bool:
    """Vrai une seule fois par jour métier, dès l'heure `at` passée (heure de Cayenne)."""
    local = (now or time.now()).astimezone(time.BUSINESS_TZ)
    if local.strftime("%H:%M") < at:
        return False
    return cache.add(f"scheduler:{name}:{local.date().isoformat()}", 1, timeout=3 * 86400)


class Command(BaseCommand):
    help = "Enfile les tâches périodiques (intervalles et tâches quotidiennes)."

    def handle(self, *args, **options):
        stop = False

        def _stop(*_):
            nonlocal stop
            stop = True

        signal.signal(signal.SIGTERM, _stop)
        signal.signal(signal.SIGINT, _stop)
        schedule = load_schedule()
        last: dict[str, float] = {}
        self.stdout.write(f"Planificateur démarré ({len(schedule)} tâches).")
        while not stop:
            now = systime.monotonic()
            for task, cadence in schedule:
                try:
                    if isinstance(cadence, int):
                        if now - last.get(task.name, -cadence) >= cadence:
                            task.enqueue()
                            last[task.name] = now
                    elif now - last.get(task.name, -60) >= 60 and daily_due(task.name, cadence):
                        task.enqueue()
                        last[task.name] = now
                except Exception:  # base indisponible un instant : on réessaie au tour suivant
                    logger.exception("Échec de l'enfilement de %s", task.name)
            for check, every in INLINE_CHECKS:
                key = f"inline:{check.__name__}"
                if now - last.get(key, -every) >= every:
                    last[key] = now
                    try:
                        check()
                    except Exception:  # le planificateur ne s'arrête jamais sur un contrôle
                        logger.exception("Échec du contrôle %s", check.__name__)
            systime.sleep(1)
