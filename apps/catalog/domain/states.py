"""Publication d'un produit (SPEC §7.1)."""

from __future__ import annotations

from collections.abc import Callable

from django.db import models

from apps.core.errors import BusinessRuleViolation
from apps.core.fsm import StateMachine, transition


class PublicationStatus(models.TextChoices):
    DRAFT = "DRAFT", "Brouillon"
    PUBLISHED = "PUBLISHED", "Publié"
    UNPUBLISHED = "UNPUBLISHED", "Dépublié"
    ARCHIVED = "ARCHIVED", "Archivé"


# Gardes complémentaires enregistrées par les modules qui dépendent du catalogue (inversion de
# dépendance : `vehicles` impose le cycle READY, `parts` la marque et l'état, `inventory` l'absence
# d'allocation avant archivage). Chaque garde lève BusinessRuleViolation.
_publish_guards: dict[str, list[Callable]] = {}
_archive_guards: list[Callable] = []


def register_publish_guard(kind: str, guard: Callable) -> None:
    if guard not in _publish_guards.setdefault(kind, []):
        _publish_guards[kind].append(guard)


def register_archive_guard(guard: Callable) -> None:
    if guard not in _archive_guards:
        _archive_guards.append(guard)


def publication_problems(product) -> list[str]:
    """Liste des manques qui empêchent la publication (CAT-05). Vide si publiable."""
    problems = []
    if not product.title.strip():
        problems.append("Le titre est obligatoire.")
    if product.category_id is None:
        problems.append("La catégorie est obligatoire.")
    if product.list_price is None or product.list_price <= 0:
        problems.append("Le prix doit être supérieur à 0.")
    if not product.images.exists():
        problems.append("Au moins une photo est obligatoire.")
    for guard in _publish_guards.get(product.kind, []):
        problems.extend(guard(product.pk))
    return problems


def _can_publish(product, ctx) -> None:
    problems = publication_problems(product)
    if problems:
        raise BusinessRuleViolation("not_publishable", " ".join(problems))


def _can_archive(product, ctx) -> None:
    for guard in _archive_guards:
        problems = guard(product.pk)
        if problems:
            raise BusinessRuleViolation("not_archivable", " ".join(problems))


S = PublicationStatus
PUBLICATION_MACHINE = StateMachine(
    states=tuple(S.values),
    transitions=(
        transition(
            S.DRAFT, S.PUBLISHED, permission="catalog.publish_product", guard=_can_publish, name="publish"
        ),
        transition(S.PUBLISHED, S.UNPUBLISHED, name="unpublish"),  # permission vérifiée par le cas d'usage
        transition(
            S.UNPUBLISHED,
            S.PUBLISHED,
            permission="catalog.publish_product",
            guard=_can_publish,
            name="republish",
        ),
        transition(
            [S.DRAFT, S.UNPUBLISHED],
            S.ARCHIVED,
            permission="catalog.archive_product",
            guard=_can_archive,
            name="archive",
        ),
    ),
)
