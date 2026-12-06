"""Machines à états (ARCHITECTURE.md §5.4, M4).

Chaque agrégat déclare ses transitions dans `domain/states.py`. Le statut n'est
modifié que par `transition_to()`, qui vérifie la transition, la permission et
la garde, puis écrit une ligne d'historique. Un test d'architecture interdit
toute autre affectation de `status`.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, ClassVar

from django.apps import apps
from django.core.exceptions import PermissionDenied
from django.db import models

from apps.core.errors import InvalidTransition

if TYPE_CHECKING:
    from apps.core.usecase import UseCaseContext

Guard = Callable[[Any, "UseCaseContext"], None]


@dataclass(frozen=True, slots=True)
class Transition:
    sources: frozenset[str]
    target: str
    permission: str | None = None
    guard: Guard | None = None
    name: str = ""


@dataclass(frozen=True)
class StateMachine:
    states: tuple[str, ...]
    transitions: tuple[Transition, ...] = field(default_factory=tuple)

    def __post_init__(self) -> None:
        for t in self.transitions:
            unknown = (set(t.sources) | {t.target}) - set(self.states)
            if unknown:
                raise ValueError(f"États inconnus dans la transition {t.name or t.target} : {unknown}")

    def find(self, source: str, target: str) -> Transition | None:
        for t in self.transitions:
            if source in t.sources and t.target == target:
                return t
        return None

    def allowed_targets(self, source: str) -> list[str]:
        return [t.target for t in self.transitions if source in t.sources]


def transition(sources: Iterable[str] | str, target: str, **kwargs: Any) -> Transition:
    if isinstance(sources, str):
        sources = [sources]
    return Transition(sources=frozenset(sources), target=target, **kwargs)


class StatefulModel(models.Model):
    """Mixin pour un agrégat à statut. Le modèle concret déclare `status`."""

    STATE_MACHINE: ClassVar[StateMachine]
    HISTORY_MODEL: ClassVar[str]

    class Meta:
        abstract = True

    def transition_to(self, target: str, *, ctx: UseCaseContext, reason: str = "") -> None:
        source = self.status  # type: ignore[attr-defined]
        rule = self.STATE_MACHINE.find(source, target)
        if rule is None:
            raise InvalidTransition(source, target)
        if rule.permission and not ctx.has_perm(rule.permission):
            raise PermissionDenied(rule.permission)
        if rule.guard is not None:
            rule.guard(self, ctx)
        self.status = target  # type: ignore[attr-defined]  # seul endroit autorisé
        if self._state.adding:
            self.save()
        else:
            self.save(update_fields=["status", "updated_at"])
        history = apps.get_model(self.HISTORY_MODEL)
        history.objects.create(
            subject=self,
            from_status=source,
            to_status=target,
            actor=ctx.actor if ctx.actor and ctx.actor.is_authenticated else None,
            reason=reason,
        )
