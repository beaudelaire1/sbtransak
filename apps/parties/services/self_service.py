"""Espace client : rattachement du compte web et fiche tenue par le client lui-même (PTY-02, ACC-01, ACC-05).

Chaque cas d'usage agit sur le seul client rattaché à l'utilisateur connecté (ACC-06). Aucun
identifiant de client n'est accepté en paramètre : il est déduit de `ctx.actor`.
"""

from __future__ import annotations

from uuid import UUID

from django.core.exceptions import PermissionDenied

from apps.core import time
from apps.core.errors import BusinessRuleViolation
from apps.core.usecase import UseCaseContext, use_case
from apps.parties.domain.phone import normalize_phone
from apps.parties.models import Address, Consent, CustomerAccount, Party
from apps.parties.services import customers


def party_id_for_user(user_id) -> UUID | None:
    return CustomerAccount.objects.filter(user_id=user_id).values_list("party_id", flat=True).first()


def own_party_id(ctx: UseCaseContext) -> UUID:
    """Le client de l'utilisateur connecté ; refus si l'utilisateur n'en a pas."""
    if ctx.actor is None or not ctx.actor.is_authenticated:
        raise PermissionDenied("account")
    party_id = party_id_for_user(ctx.actor.pk)
    if party_id is None:
        raise PermissionDenied("account")
    return party_id


@use_case(public=True, audit="parties.account.attach")
def attach_web_account(ctx: UseCaseContext, *, email_verified: bool) -> UUID:
    """PTY-02 : rattache le compte à un client existant de même e-mail vérifié, sinon crée le client.

    Idempotent : un compte déjà rattaché renvoie son client. Un client déjà rattaché à un autre
    compte n'est jamais repris ; un nouveau client est alors créé (la gestion fusionnera, PTY-05).
    """
    user = ctx.actor
    if user is None or not user.is_authenticated:
        raise PermissionDenied("account")
    existing = party_id_for_user(user.pk)
    if existing:
        return existing
    if not email_verified:
        raise BusinessRuleViolation("email_unverified", "Confirmez d'abord votre adresse e-mail.")
    email = user.email.strip().lower()
    party = (
        Party.objects.select_for_update(of=("self",))
        .filter(email__iexact=email, archived_at__isnull=True, web_account__isnull=True)
        .order_by("created_at")
        .first()
    )
    attached_by = "EMAIL_MATCH"
    if party is None:
        attached_by = "CREATED"
        party = Party.objects.create(
            kind=Party.Kind.PERSON,
            first_name=(user.first_name or "").strip()[:100],
            last_name=(user.last_name or "").strip()[:100],
            email=email,
            fiscal_residence_declared_at=time.now(),
        )
    CustomerAccount.objects.create(party=party, user=user, attached_by=attached_by)
    ctx.audit(party, web_account=str(user.pk), attached_by=attached_by)
    return party.pk


@use_case(public=True, audit="parties.self.profile")
def update_my_profile(
    ctx: UseCaseContext,
    *,
    expected_version: int,
    first_name: str,
    last_name: str,
    phone: str = "",
    company_name: str = "",
    fiscal_residence: str = "FR",
) -> Party:
    """ACC-01. L'e-mail reste celui du compte ; SIRET, notes et type restent tenus par la gestion."""
    party = Party.objects.select_for_update().get(pk=own_party_id(ctx))
    if not last_name.strip() and not (party.kind == Party.Kind.ORGANIZATION and company_name.strip()):
        raise BusinessRuleViolation("last_name", "Indiquez votre nom.", field="last_name")
    if fiscal_residence not in Party.FiscalResidence.values:
        raise BusinessRuleViolation(
            "fiscal_residence", "Résidence fiscale inconnue.", field="fiscal_residence"
        )
    try:
        phone_value = normalize_phone(phone)
    except ValueError as exc:
        raise BusinessRuleViolation("phone", "Téléphone invalide.", field="phone") from exc
    values = {
        "first_name": first_name.strip()[:100],
        "last_name": last_name.strip()[:100],
        "phone": phone_value,
    }
    if party.kind == Party.Kind.ORGANIZATION and company_name.strip():
        values["company_name"] = company_name.strip()[:160]
    if party.fiscal_residence != fiscal_residence:
        values["fiscal_residence"] = fiscal_residence
        values["fiscal_residence_declared_at"] = time.now()
    for k, v in values.items():
        setattr(party, k, v)
    party.save_versioned(expected_version=expected_version, update_fields=list(values))
    ctx.audit(party, **{k: str(v) for k, v in values.items()})
    return party


@use_case(public=True, audit="parties.self.address")
def save_my_address(ctx: UseCaseContext, *, address_id: UUID | None = None, **values) -> Address:
    party_id = own_party_id(ctx)
    if address_id is not None and not Address.objects.filter(pk=address_id, party_id=party_id).exists():
        raise Address.DoesNotExist
    return customers.save_address.__wrapped__(ctx, party_id=party_id, address_id=address_id, **values)


@use_case(public=True, audit="parties.self.address_remove")
def remove_my_address(ctx: UseCaseContext, *, address_id: UUID) -> None:
    party_id = own_party_id(ctx)
    customers.remove_address.__wrapped__(ctx, party_id=party_id, address_id=address_id)


@use_case(public=True, audit="parties.self.consent")
def set_my_consent(ctx: UseCaseContext, *, channel: str, granted: bool, text: str) -> Consent:
    """PTY-06 : le texte présenté est conservé avec le choix du client."""
    return customers.record_consent.__wrapped__(
        ctx, party_id=own_party_id(ctx), channel=channel, granted=granted, text=text, source="espace client"
    )


def personal_data(party_id: UUID) -> dict:
    """ACC-05 : données personnelles tenues par le module (le justificatif chiffré n'est pas exporté)."""
    p = Party.objects.get(pk=party_id)
    return {
        "identite": {
            "type": p.get_kind_display(),
            "prenom": p.first_name,
            "nom": p.last_name,
            "raison_sociale": p.company_name,
            "siret": p.siret or "",
            "tva_intracommunautaire": p.vat_number,
            "email": p.email,
            "telephone": p.phone,
            "residence_fiscale": p.get_fiscal_residence_display(),
            "client_depuis": p.created_at.isoformat(),
        },
        "adresses": [
            {
                "libelle": a.label,
                "adresse": a.as_lines(),
                "facturation_par_defaut": a.is_default_billing,
                "livraison_par_defaut": a.is_default_delivery,
            }
            for a in p.addresses.all()
        ],
        "consentements": [
            {
                "canal": c.get_channel_display(),
                "accepte": c.granted,
                "texte": c.text,
                "recueilli_via": c.source,
                "date": c.created_at.isoformat(),
            }
            for c in p.consents.all()
        ],
        "justificatifs_identite": [
            {
                "type": customers.DOCUMENT_TYPES.get(r.document_type, r.document_type),
                "date": r.created_at.isoformat(),
            }
            for r in p.identity_records.all()
        ],
    }
