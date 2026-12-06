"""Création d'un tiers société (fournisseurs, PRC-01). À appeler dans la transaction d'un cas d'usage."""

from __future__ import annotations

import re

from apps.core.errors import BusinessRuleViolation
from apps.parties.domain.phone import normalize_phone
from apps.parties.models import Party


def _clean(company_name: str, siret: str, email: str, phone: str) -> tuple[str, str, str, str]:
    name = company_name.strip()
    if not name:
        raise BusinessRuleViolation(
            "company_name", "La raison sociale est obligatoire.", field="company_name"
        )
    siret_value = re.sub(r"\s", "", siret or "")
    if siret_value and not re.fullmatch(r"[0-9]{14}", siret_value):
        raise BusinessRuleViolation("siret", "Le SIRET compte 14 chiffres.", field="siret")
    try:
        phone_value = normalize_phone(phone)
    except ValueError as exc:
        raise BusinessRuleViolation("phone", "Téléphone invalide.", field="phone") from exc
    return name, siret_value, (email or "").strip().lower(), phone_value


def create_organization(
    *, company_name: str, siret: str = "", email: str = "", phone: str = ""
) -> tuple[Party, bool]:
    """Rattache à la société de même SIRET, sinon de même e-mail ; la crée sinon."""
    name, siret_value, email_value, phone_value = _clean(company_name, siret, email, phone)
    if siret_value:
        existing = Party.objects.filter(siret=siret_value).first()
        if existing:
            return existing, False
    if email_value:
        existing = Party.objects.filter(kind=Party.Kind.ORGANIZATION, email__iexact=email_value).first()
        if existing:
            return existing, False
    party = Party.objects.create(
        kind=Party.Kind.ORGANIZATION,
        company_name=name[:160],
        siret=siret_value or None,
        email=email_value,
        phone=phone_value,
    )
    return party, True


def update_organization(
    party_id, *, company_name: str, siret: str = "", email: str = "", phone: str = ""
) -> Party:
    """Identité d'une société existante. Le SIRET reste unique entre tiers."""
    party = Party.objects.select_for_update().get(pk=party_id, kind=Party.Kind.ORGANIZATION)
    name, siret_value, email_value, phone_value = _clean(company_name, siret, email, phone)
    if siret_value and Party.objects.filter(siret=siret_value).exclude(pk=party.pk).exists():
        raise BusinessRuleViolation("siret", "Ce SIRET est déjà celui d'un autre tiers.", field="siret")
    party.company_name, party.siret, party.email, party.phone = (
        name[:160],
        siret_value or None,
        email_value,
        phone_value,
    )
    party.save(update_fields=["company_name", "siret", "email", "phone", "updated_at"])
    return party
