"""Prospects, interactions et relances (SPEC CRM-05 à CRM-09, §7.12)."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from uuid import UUID

from apps.core import time
from apps.core.errors import BusinessRuleViolation
from apps.core.usecase import UseCaseContext, use_case
from apps.crm import selectors
from apps.crm.domain.states import FollowUpStatus, InquiryOutcome, InquiryStatus, LeadStatus
from apps.crm.events import FollowUpDue, LeadClosed
from apps.crm.models import FollowUp, Interaction, Lead
from apps.crm.services.inquiries import assignable_user_ids, mark_responded, visible_inquiry
from apps.parties import api as parties


def _assignee(ctx: UseCaseContext, user_id: UUID | None) -> UUID:
    user_id = user_id or ctx.actor.pk
    if user_id != ctx.actor.pk and not selectors.is_manager(ctx.actor):
        raise BusinessRuleViolation(
            "assign_self_only", "Seul le responsable commercial attribue à un autre collaborateur."
        )
    if user_id not in assignable_user_ids():
        raise BusinessRuleViolation(
            "assignee", "Ce collaborateur ne suit pas de prospects.", field="assigned_to"
        )
    return user_id


def _value(value: Decimal | None) -> Decimal | None:
    if value is not None and value < 0:
        raise BusinessRuleViolation(
            "estimated_value", "La valeur estimée est positive.", field="estimated_value"
        )
    return value


def visible_lead(ctx: UseCaseContext, lead_id: UUID) -> Lead:
    return selectors.leads_visible_to(ctx.actor).select_for_update(of=("self",)).get(pk=lead_id)


@use_case(permission="crm.manage_leads", audit="crm.lead.create")
def create_lead(
    ctx: UseCaseContext,
    *,
    party_id: UUID,
    title: str,
    assigned_to_id: UUID | None = None,
    estimated_value: Decimal | None = None,
    product_id: UUID | None = None,
) -> Lead:
    if not title.strip():
        raise BusinessRuleViolation("title", "Décrivez le besoin.", field="title")
    lead = Lead.objects.create(
        party_id=party_id,
        title=title.strip()[:160],
        assigned_to_id=_assignee(ctx, assigned_to_id),
        estimated_value=_value(estimated_value),
        product_id=product_id,
    )
    ctx.audit(lead, title=lead.title, party_id=str(party_id))
    return lead


@use_case(permission="crm.manage_leads", audit="crm.inquiry.convert")
def convert_inquiry(
    ctx: UseCaseContext, *, inquiry_id: UUID, title: str, estimated_value: Decimal | None = None
) -> Lead:
    """Une demande devient un prospect (CRM-05) ; elle est close « convertie »."""
    inquiry = visible_inquiry(ctx, inquiry_id)
    if inquiry.status == InquiryStatus.CLOSED:
        raise BusinessRuleViolation("inquiry_closed", "Cette demande est close.")
    lead = Lead.objects.create(
        party_id=inquiry.party_id,
        title=(title.strip() or inquiry.subject or inquiry.get_kind_display())[:160],
        assigned_to_id=inquiry.assigned_to_id or ctx.actor.pk,
        estimated_value=_value(estimated_value),
        product_id=inquiry.product_id,
    )
    inquiry.lead = lead
    inquiry.outcome = InquiryOutcome.CONVERTED
    inquiry.first_response_at = inquiry.first_response_at or time.now()
    inquiry.save(update_fields=["lead", "outcome", "first_response_at", "updated_at"])
    inquiry.transition_to(InquiryStatus.CLOSED, ctx=ctx, reason="Convertie en prospect")
    ctx.audit(lead, inquiry_id=str(inquiry.pk), title=lead.title)
    return lead


@use_case(permission="crm.manage_leads", audit="crm.lead.update")
def update_lead(
    ctx: UseCaseContext,
    *,
    lead_id: UUID,
    expected_version: int,
    title: str,
    estimated_value: Decimal | None,
    assigned_to_id: UUID,
) -> Lead:
    lead = visible_lead(ctx, lead_id)
    if lead.status != LeadStatus.OPEN:
        raise BusinessRuleViolation("lead_closed", "Rouvrez le prospect avant de le modifier.")
    lead.title = title.strip()[:160] or lead.title
    lead.estimated_value = _value(estimated_value)
    if assigned_to_id != lead.assigned_to_id:
        lead.assigned_to_id = _assignee(ctx, assigned_to_id)
    lead.save_versioned(
        expected_version=expected_version, update_fields=["title", "estimated_value", "assigned_to_id"]
    )
    ctx.audit(lead, title=lead.title, assigned_to=str(lead.assigned_to_id))
    return lead


@use_case(permission="crm.manage_leads", audit="crm.lead.lose")
def lose_lead(ctx: UseCaseContext, *, lead_id: UUID, reason: str) -> Lead:
    lead = visible_lead(ctx, lead_id)
    lead.lost_reason = reason.strip()[:300]
    lead.closed_at = time.now()
    if not lead.lost_reason:
        raise BusinessRuleViolation("lost_reason", "Indiquez le motif de perte.", field="lost_reason")
    lead.save(update_fields=["lost_reason", "closed_at", "updated_at"])
    lead.transition_to(LeadStatus.LOST, ctx=ctx, reason=lead.lost_reason)
    _cancel_open_follow_ups(lead, ctx)
    ctx.audit(lead, reason=lead.lost_reason)
    ctx.emit(LeadClosed(lead_id=lead.pk, status=LeadStatus.LOST))
    return lead


@use_case(permission="crm.manage_leads", audit="crm.lead.reopen")
def reopen_lead(ctx: UseCaseContext, *, lead_id: UUID) -> Lead:
    lead = visible_lead(ctx, lead_id)
    lead.transition_to(LeadStatus.OPEN, ctx=ctx, reason="Réouverture")
    lead.lost_reason = ""
    lead.closed_at = None
    lead.save(update_fields=["lost_reason", "closed_at", "updated_at"])
    ctx.audit(lead)
    return lead


@use_case(public=True, audit="crm.lead.win")
def win_lead(ctx: UseCaseContext, *, lead_id: UUID, order_id: str) -> bool:
    """Clôture automatique « gagné » à la confirmation d'une commande (CRM-08). Système, idempotent."""
    lead = Lead.objects.select_for_update().get(pk=lead_id)
    if lead.status != LeadStatus.OPEN:
        return False
    lead.closed_at = time.now()
    lead.save(update_fields=["closed_at", "updated_at"])
    lead.transition_to(LeadStatus.WON, ctx=ctx, reason=f"Commande confirmée {order_id}")
    _cancel_open_follow_ups(lead, ctx)
    ctx.audit(lead, order_id=order_id)
    ctx.emit(LeadClosed(lead_id=lead.pk, status=LeadStatus.WON))
    return True


def _cancel_open_follow_ups(lead: Lead, ctx: UseCaseContext) -> None:
    for follow_up in lead.follow_ups.filter(status=FollowUpStatus.TODO).select_for_update():
        follow_up.transition_to(FollowUpStatus.CANCELLED, ctx=ctx, reason="Prospect clos")


@use_case(permission="crm.manage_leads", audit="crm.interaction.record")
def record_interaction(
    ctx: UseCaseContext,
    *,
    party_id: UUID | None = None,
    kind: str,
    content: str,
    occurred_at: datetime | None = None,
    lead_id: UUID | None = None,
    inquiry_id: UUID | None = None,
) -> Interaction:
    """Interaction datée et typée, rattachée au tiers (CRM-06). Sur une demande : première réponse."""
    inquiry = visible_inquiry(ctx, inquiry_id) if inquiry_id else None
    lead = visible_lead(ctx, lead_id) if lead_id else None
    party_id = (inquiry.party_id if inquiry else None) or (lead.party_id if lead else None) or party_id
    if party_id is None:
        raise BusinessRuleViolation("party", "Choisissez le client concerné.", field="party")
    if kind not in Interaction.Kind.values:
        raise BusinessRuleViolation("kind", "Type d'interaction inconnu.", field="kind")
    if not content.strip():
        raise BusinessRuleViolation("content", "Décrivez l'échange.", field="content")
    when = occurred_at or time.now()
    if when > time.now():
        raise BusinessRuleViolation(
            "occurred_at", "Une interaction ne peut pas être dans le futur.", field="occurred_at"
        )
    interaction = Interaction.objects.create(
        party_id=party_id,
        lead=lead or (inquiry.lead if inquiry else None),
        inquiry=inquiry,
        kind=kind,
        content=content.strip(),
        author=ctx.actor,
        occurred_at=when,
    )
    if inquiry is not None and inquiry.status != InquiryStatus.CLOSED:
        mark_responded(inquiry, ctx)
    ctx.audit(interaction, kind=kind, party_id=str(party_id))
    return interaction


@use_case(permission="crm.manage_leads", audit="crm.follow_up.schedule")
def schedule_follow_up(
    ctx: UseCaseContext,
    *,
    due_at: datetime,
    notes: str = "",
    party_id: UUID | None = None,
    lead_id: UUID | None = None,
    assigned_to_id: UUID | None = None,
) -> FollowUp:
    """Relance avec échéance et responsable (CRM-07)."""
    lead = visible_lead(ctx, lead_id) if lead_id else None
    party_id = lead.party_id if lead else party_id
    if party_id is None:
        raise BusinessRuleViolation("party", "Choisissez le client concerné.", field="party")
    if lead and lead.status != LeadStatus.OPEN:
        raise BusinessRuleViolation("lead_closed", "Ce prospect est clos.")
    follow_up = FollowUp.objects.create(
        party_id=party_id,
        lead=lead,
        assigned_to_id=_assignee(ctx, assigned_to_id or (lead.assigned_to_id if lead else None)),
        due_at=due_at,
        notes=notes.strip()[:300],
    )
    ctx.audit(follow_up, due_at=due_at.isoformat(), assigned_to=str(follow_up.assigned_to_id))
    return follow_up


def _visible_follow_up(ctx: UseCaseContext, follow_up_id: UUID) -> FollowUp:
    return selectors.follow_ups_visible_to(ctx.actor).select_for_update(of=("self",)).get(pk=follow_up_id)


@use_case(permission="crm.manage_leads", audit="crm.follow_up.complete")
def complete_follow_up(ctx: UseCaseContext, *, follow_up_id: UUID, note: str = "") -> FollowUp:
    follow_up = _visible_follow_up(ctx, follow_up_id)
    follow_up.done_at = time.now()
    follow_up.save(update_fields=["done_at", "updated_at"])
    follow_up.transition_to(FollowUpStatus.DONE, ctx=ctx, reason=note[:300])
    ctx.audit(follow_up)
    return follow_up


@use_case(permission="crm.manage_leads", audit="crm.follow_up.cancel")
def cancel_follow_up(ctx: UseCaseContext, *, follow_up_id: UUID, reason: str = "") -> FollowUp:
    follow_up = _visible_follow_up(ctx, follow_up_id)
    follow_up.transition_to(FollowUpStatus.CANCELLED, ctx=ctx, reason=reason[:300])
    ctx.audit(follow_up, reason=reason)
    return follow_up


@use_case(public=True, audit="crm.follow_up.remind")
def remind_follow_up(ctx: UseCaseContext, *, follow_up_id: UUID) -> bool:
    """Relance échue : notification au commercial, une seule fois (SPEC §12). Système."""
    follow_up = FollowUp.objects.select_for_update().get(pk=follow_up_id)
    if follow_up.status != FollowUpStatus.TODO or follow_up.reminded_at or follow_up.due_at > time.now():
        return False
    follow_up.reminded_at = time.now()
    follow_up.save(update_fields=["reminded_at", "updated_at"])
    ctx.audit(follow_up)
    ctx.emit(FollowUpDue(follow_up_id=follow_up.pk, assigned_to_id=follow_up.assigned_to_id))
    return True


@use_case(permission="crm.manage_leads", audit="crm.client.import")
def import_client(
    ctx: UseCaseContext, *, first_name: str, last_name: str, email: str, phone: str
) -> tuple[UUID, bool]:
    """Reprise de données (D-21) : rattache ou crée le tiers, sans doublon (CRM-02)."""
    if not (email.strip() or phone.strip()):
        raise BusinessRuleViolation("contact_required", "Un e-mail ou un téléphone est obligatoire.")
    if not (first_name.strip() or last_name.strip()):
        raise BusinessRuleViolation("name_required", "Le nom est obligatoire.")
    try:
        ref, created = parties.match_or_create_party(
            first_name=first_name, last_name=last_name, email=email, phone=phone
        )
    except ValueError as exc:
        raise BusinessRuleViolation("phone_invalid", "Téléphone invalide.") from exc
    ctx.audit(("parties.Party", str(ref.id)), created=created)
    return ref.id, created
