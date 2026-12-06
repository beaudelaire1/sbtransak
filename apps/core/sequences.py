"""Numérotation sans trou (ADR-006, M5).

`next_number()` verrouille la ligne de séquence dans la transaction ouverte du
cas d'usage qui émet le document. Si la transaction échoue, le numéro n'est
pas consommé : aucun trou possible.
"""

from django.db import connection, transaction

from apps.core.models import NumberSequence


def next_number(key: str, period: str) -> int:
    if not connection.in_atomic_block:
        raise RuntimeError("next_number() doit être appelé dans une transaction ouverte.")
    NumberSequence.objects.get_or_create(key=key, period=period)
    seq = NumberSequence.objects.select_for_update().get(key=key, period=period)
    value = seq.next_value
    seq.next_value = value + 1
    seq.save(update_fields=["next_value", "updated_at"])
    return value


__all__ = ["next_number", "transaction"]
