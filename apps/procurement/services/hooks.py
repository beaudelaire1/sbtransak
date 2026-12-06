"""Point d'extension : inscription au registre des biens d'occasion reçus (REG-01, BR-60).

`procurement` et `registry` sont dans la même couche et ne s'importent pas. La couche de composition
(`backoffice`) branche ici, au démarrage, une fonction qui décide si le bien est d'occasion et
l'inscrit au registre, dans la transaction de la réception (ARCHITECTURE §4.2, inversion de dépendance).
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date
from decimal import Decimal
from typing import Protocol
from uuid import UUID

from apps.core.usecase import UseCaseContext


class UsedGoodsRecorder(Protocol):
    def __call__(
        self,
        ctx: UseCaseContext,
        *,
        product_id: UUID,
        identification: str,
        seller_id: UUID,
        identity: dict,
        price: Decimal,
        landed: Decimal,
        payment_method: str,
        source: str,
        source_reference: str,
        acquired_at: date,
    ) -> UUID | None: ...


_recorder: Callable[..., UUID | None] | None = None


def register_used_goods_recorder(fn: UsedGoodsRecorder) -> None:
    global _recorder
    _recorder = fn


def record_used_goods(ctx: UseCaseContext, **kwargs) -> UUID | None:
    """Appelé pour chaque ligne reçue. Renvoie l'identifiant de l'inscription, ou None si le bien est neuf."""
    if _recorder is None:  # jamais d'entrée de stock sans contrôle du registre
        raise RuntimeError("Registre non branché : register_used_goods_recorder() n'a pas été appelé.")
    return _recorder(ctx, **kwargs)
