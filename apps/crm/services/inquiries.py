"""Traitement des demandes (SPEC CRM-03, CRM-04, §7.11)."""

from __future__ import annotations

from uuid import UUID

from django.db.models import Max

from apps.core import api as core
from apps.core import time
from apps.core.errors import BusinessRuleViolation
from apps.core.usecase import UseCaseContext, use_case
from apps.crm import selectors
from apps.crm.domain.business_hours import add_business_hours
from apps.crm.domain.states import InquiryOutcome, InquiryStatus
from apps.crm.events import InquiryAssigned, InquiryEscalated
from apps.crm.models import Inquiry
from apps.identity import api as identity

ASSIGNABLE_ROLES = ("COMMERCIAL", "RESPONSABLE_COMMERCIAL", "DIRECTION")


def next_commercial() -> UUID | None:
    """Tourniquet : le commercial actif dont la dernière attribution est la plus ancienne."""
    ids = sorted(identity.user_ids_for_role("COMMERCIAL"), key=str)
    if not ids:
        return None
    last = dict(
        Inquiry.objects.filter(assigned_to_id__in=ids)
        .values_list("assigned_to_id")
        .annotate(last=Max("created_at"))
    )
    never = [i for i in ids if i not in last]
    return never[0] if never else min(ids, key=lambda i: last[i])


def assignable_user_ids() -> list[UUID]:
    found: list[UUID] = []
    for role in ASSIGNABLE_ROLES:
        found += [u for u in identity.user_ids_for_role(role) if u not in found]
    return found


def visible_inquiry(ctx: UseCaseContext, inquiry_id: UUID, *, lock: bool = True) -> Inquiry:
    """Demande visible par l'acteur (CRM-09). Hors périmètre : `DoesNotExist`, rendu en 404."""
    qs = selectors.inquiries_visible_to(ctx.actor)
    if lock:
        qs = qs.select_for_update(of=("self",))
    return qs.get(pk=inquiry_id)


@use_case(permission="crm.change_inquiry", audit="crm.inquiry.assign")
def assign_inquiry(ctx: UseCaseContext, *, inquiry_id: UUID, user_id: UUID) -> Inquiry:
    """Attribution manuelle. Un commercial ne peut que prendre une demande pour lui-même."""
    inquiry = visible_inquiry(ctx, inquiry_id)
    if inquiry.status == InquiryStatus.CLOSED:
        raise BusinessRuleViolation("inquiry_closed", "Cette demande est close.")
    if not selectors.is_manager(ctx.actor) and user_id != ctx.actor.pk:
        raise BusinessRuleViolation(
            "assign_self_only", "Vous ne pouvez prendre une demande que pour vous-même."
        )
    if user_id not in assignable_user_ids():
        raise BusinessRuleViolation(
            "assignee", "Ce collaborateur ne traite pas les demandes.", field="user_id"
        )
    previous = inquiry.assigned_to_id
    inquiry.assigned_to_id = user_id
    inquiry.save(update_fields=["assigned_to", "updated_at"])  # transition_to n'enregistre que le statut
    if inquiry.status == InquiryStatus.NEW:
        inquiry.transition_to(InquiryStatus.ASSIGNED, ctx=ctx, reason="Attribution")
    ctx.audit(inquiry, assigned_to=str(user_id), previous=str(previous) if previous else None)
    if previous != user_id:
        ctx.emit(InquiryAssigned(inquiry_id=inquiry.pk, assigned_to_id=user_id, automatic=False))
    return inquiry


def mark_responded(inquiry: Inquiry, ctx: UseCaseContext) -> None:
    """Première interaction : la demande passe « en cours » (§7.11) et l'escalade s'arrête."""
    if inquiry.status == InquiryStatus.NEW:
        inquiry.assigned_to_id = inquiry.assigned_to_id or ctx.actor.pk
        inquiry.save(update_fields=["assigned_to", "updated_at"])
        inquiry.transition_to(InquiryStatus.ASSIGNED, ctx=ctx, reason="Prise en charge")
    if inquiry.status == InquiryStatus.ASSIGNED:
        inquiry.transition_to(InquiryStatus.IN_PROGRESS, ctx=ctx, reason="Première interaction")
    if inquiry.first_response_at is None:
        inquiry.first_response_at = time.now()
        inquiry.save(update_fields=["first_response_at", "updated_at"])


@use_case(permission="crm.change_inquiry", audit="crm.inquiry.close")
def close_inquiry(ctx: UseCaseContext, *, inquiry_id: UUID, outcome: str, note: str = "") -> Inquiry:
    inquiry = visible_inquiry(ctx, inquiry_id)
    if outcome not in InquiryOutcome.values:
        raise BusinessRuleViolation("outcome_required", "Indiquez l'issue de la demande.", field="outcome")
    if outcome == InquiryOutcome.CONVERTED and not inquiry.lead_id:
        raise BusinessRuleViolation(
            "convert_with_lead", "Une demande convertie est rattachée à un prospect.", field="outcome"
        )
    inquiry.outcome = outcome
    inquiry.first_response_at = inquiry.first_response_at or time.now()
    inquiry.save(update_fields=["outcome", "first_response_at", "updated_at"])
    inquiry.transition_to(InquiryStatus.CLOSED, ctx=ctx, reason=note[:300])
    ctx.audit(inquiry, outcome=outcome)
    return inquiry


def escalation_deadline(inquiry: Inquiry):
    s = core.operating_settings()
    return add_business_hours(
        inquiry.created_at,
        s.inquiry_escalation_hours,
        open_hour=s.business_hours_start,
        close_hour=s.business_hours_end,
        days=s.business_days,
    )


@use_case(public=True, audit="crm.inquiry.escalate")
def escalate_inquiry(ctx: UseCaseContext, *, inquiry_id: UUID) -> bool:
    """Remontée au responsable commercial d'une demande sans réponse dans le délai (CRM-04). Système."""
    inquiry = Inquiry.objects.select_for_update().get(pk=inquiry_id)
    if (
        inquiry.escalated_at
        or inquiry.first_response_at
        or inquiry.status not in (InquiryStatus.NEW, InquiryStatus.ASSIGNED)
        or escalation_deadline(inquiry) > time.now()
    ):
        return False
    inquiry.escalated_at = time.now()
    inquiry.save(update_fields=["escalated_at", "updated_at"])
    ctx.audit(inquiry, escalated=True)
    ctx.emit(InquiryEscalated(inquiry_id=inquiry.pk))
    return True
