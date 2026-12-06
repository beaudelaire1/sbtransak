"""Façade publique du module `crm`."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from uuid import UUID

from django.db.models import Q

from apps.core import time
from apps.crm import selectors
from apps.crm.domain.states import FollowUpStatus, InquiryOutcome, InquiryStatus, LeadStatus
from apps.crm.models import FollowUp, Inquiry, Interaction, Lead
from apps.crm.services.inquiries import (
    assign_inquiry,
    assignable_user_ids,
    close_inquiry,
    escalation_deadline,
)
from apps.crm.services.leads import (
    cancel_follow_up,
    complete_follow_up,
    convert_inquiry,
    create_lead,
    import_client,
    lose_lead,
    record_interaction,
    reopen_lead,
    schedule_follow_up,
    update_lead,
)
from apps.crm.services.submit_inquiry import submit_inquiry
from apps.parties import api as parties

InquiryKind = Inquiry.Kind
InquiryChannel = Inquiry.Channel
InteractionKind = Interaction.Kind


@dataclass(frozen=True, slots=True)
class HistoryLine:
    from_status: str
    to_status: str
    actor: str
    reason: str
    at: datetime


@dataclass(frozen=True, slots=True)
class InquiryView:
    id: UUID
    kind: str
    kind_label: str
    channel_label: str
    status: str
    status_label: str
    subject: str
    message: str
    party_id: UUID
    party_name: str
    party_email: str
    party_phone: str
    assigned_to: str
    assigned_to_id: UUID | None
    created_at: datetime
    product_id: UUID | None = None
    lead_id: UUID | None = None
    outcome_label: str = ""
    first_response_at: datetime | None = None
    escalated_at: datetime | None = None


def _view(i: Inquiry) -> InquiryView:
    return InquiryView(
        id=i.pk,
        kind=i.kind,
        kind_label=i.get_kind_display(),
        channel_label=i.get_channel_display(),
        status=i.status,
        status_label=i.get_status_display(),
        subject=i.subject,
        message=i.message,
        party_id=i.party_id,
        party_name=i.party.display_name,
        party_email=i.party.email,
        party_phone=i.party.phone,
        assigned_to=i.assigned_to.get_full_name() if i.assigned_to else "",
        assigned_to_id=i.assigned_to_id,
        created_at=i.created_at,
        product_id=i.product_id,
        lead_id=i.lead_id,
        outcome_label=i.get_outcome_display() if i.outcome else "",
        first_response_at=i.first_response_at,
        escalated_at=i.escalated_at,
    )


@dataclass(frozen=True, slots=True)
class LeadView:
    id: UUID
    version: int
    title: str
    status: str
    status_label: str
    party_id: UUID
    party_name: str
    party_email: str
    party_phone: str
    assigned_to: str
    assigned_to_id: UUID
    estimated_value: Decimal | None
    product_id: UUID | None
    lost_reason: str
    created_at: datetime
    closed_at: datetime | None


def _lead_view(lead: Lead) -> LeadView:
    return LeadView(
        id=lead.pk,
        version=lead.version,
        title=lead.title,
        status=lead.status,
        status_label=lead.get_status_display(),
        party_id=lead.party_id,
        party_name=lead.party.display_name,
        party_email=lead.party.email,
        party_phone=lead.party.phone,
        assigned_to=lead.assigned_to.get_full_name(),
        assigned_to_id=lead.assigned_to_id,
        estimated_value=lead.estimated_value,
        product_id=lead.product_id,
        lost_reason=lead.lost_reason,
        created_at=lead.created_at,
        closed_at=lead.closed_at,
    )


@dataclass(frozen=True, slots=True)
class FollowUpView:
    id: UUID
    party_id: UUID
    party_name: str
    lead_id: UUID | None
    lead_title: str
    assigned_to: str
    due_at: datetime
    status: str
    status_label: str
    notes: str
    overdue: bool


def _follow_up_view(f: FollowUp) -> FollowUpView:
    return FollowUpView(
        id=f.pk,
        party_id=f.party_id,
        party_name=f.party.display_name,
        lead_id=f.lead_id,
        lead_title=f.lead.title if f.lead else "",
        assigned_to=f.assigned_to.get_full_name(),
        due_at=f.due_at,
        status=f.status,
        status_label=f.get_status_display(),
        notes=f.notes,
        overdue=f.status == FollowUpStatus.TODO and f.due_at <= time.now(),
    )


@dataclass(frozen=True, slots=True)
class InteractionView:
    id: UUID
    kind_label: str
    content: str
    author: str
    occurred_at: datetime


def _history(model_obj) -> list[HistoryLine]:
    return [
        HistoryLine(
            h.from_status,
            h.to_status,
            h.actor.get_full_name() if h.actor else "Système",
            h.reason,
            h.created_at,
        )
        for h in model_obj.status_changes.select_related("actor").order_by("created_at")
    ]


# --- Demandes --------------------------------------------------------------------------------


def get_inquiry(inquiry_id: UUID) -> InquiryView:
    """Lecture système (gestionnaires d'événements). Les vues passent par `inquiry_for`."""
    return _view(Inquiry.objects.select_related("party", "assigned_to").get(pk=inquiry_id))


def inquiries_for(
    user, *, status: str | None = None, mine: bool = False, query: str = "", limit: int = 50, offset: int = 0
) -> list[InquiryView]:
    qs = selectors.inquiries_visible_to(user)
    if status == "OPEN":
        qs = qs.exclude(status=InquiryStatus.CLOSED)
    elif status in InquiryStatus.values:
        qs = qs.filter(status=status)
    elif status == "UNASSIGNED":
        qs = qs.filter(assigned_to__isnull=True).exclude(status=InquiryStatus.CLOSED)
    elif status == "ESCALATED":
        qs = qs.filter(escalated_at__isnull=False, first_response_at__isnull=True).exclude(
            status=InquiryStatus.CLOSED
        )
    if mine:
        qs = qs.filter(assigned_to=user)
    if query:
        qs = qs.filter(Q(party_id__in=parties.search_party_ids(query)) | Q(subject__icontains=query))
    return [_view(i) for i in qs[offset : offset + limit]]


def inquiry_for(user, inquiry_id: UUID) -> InquiryView:
    """Fiche d'une demande visible par l'utilisateur ; sinon `DoesNotExist` (rendu en 404)."""
    return _view(selectors.inquiries_visible_to(user).get(pk=inquiry_id))


def inquiry_history(user, inquiry_id: UUID) -> list[HistoryLine]:
    return _history(selectors.inquiries_visible_to(user).get(pk=inquiry_id))


def inquiry_deadline(inquiry_id: UUID) -> datetime:
    return escalation_deadline(Inquiry.objects.get(pk=inquiry_id))


def can_view_inquiries(user) -> bool:
    return user.has_perm("crm.view_inquiry")


def is_sales_manager(user) -> bool:
    return selectors.is_manager(user)


def unassigned_inquiries_count(user) -> int:
    return (
        selectors.inquiries_visible_to(user)
        .filter(assigned_to__isnull=True)
        .exclude(status=InquiryStatus.CLOSED)
        .count()
    )


def escalated_inquiries_count(user) -> int:
    return (
        selectors.inquiries_visible_to(user)
        .filter(escalated_at__isnull=False, first_response_at__isnull=True)
        .exclude(status=InquiryStatus.CLOSED)
        .count()
    )


def inquiries_for_party(party_id: UUID, *, limit: int = 50) -> list[InquiryView]:
    """Demandes d'un client (espace client, ACC-02). L'appelant garantit que le tiers est le sien."""
    qs = Inquiry.objects.select_related("party", "assigned_to").filter(party_id=party_id)
    return [_view(i) for i in qs[:limit]]


# --- Prospects, relances, interactions -------------------------------------------------------


def leads_for(
    user, *, status: str | None = None, query: str = "", limit: int = 50, offset: int = 0
) -> list[LeadView]:
    qs = selectors.leads_visible_to(user)
    if status in LeadStatus.values:
        qs = qs.filter(status=status)
    if query:
        qs = qs.filter(Q(title__icontains=query) | Q(party_id__in=parties.search_party_ids(query)))
    return [_lead_view(lead) for lead in qs[offset : offset + limit]]


def lead_for(user, lead_id: UUID) -> LeadView:
    return _lead_view(selectors.leads_visible_to(user).get(pk=lead_id))


def lead_history(user, lead_id: UUID) -> list[HistoryLine]:
    return _history(selectors.leads_visible_to(user).get(pk=lead_id))


def open_leads_value(user) -> Decimal:
    from django.db.models import Sum

    total = (
        selectors.leads_visible_to(user)
        .filter(status=LeadStatus.OPEN)
        .aggregate(v=Sum("estimated_value"))["v"]
    )
    return total or Decimal("0")


def follow_ups_for(
    user,
    *,
    todo_only: bool = True,
    due_before: datetime | None = None,
    lead_id: UUID | None = None,
    limit: int = 100,
) -> list[FollowUpView]:
    qs = selectors.follow_ups_visible_to(user)
    if todo_only:
        qs = qs.filter(status=FollowUpStatus.TODO)
    if due_before:
        qs = qs.filter(due_at__lte=due_before)
    if lead_id:
        qs = qs.filter(lead_id=lead_id)
    return [_follow_up_view(f) for f in qs[:limit]]


def follow_ups_due_today(user) -> list[FollowUpView]:
    """Relances du jour et en retard du collaborateur (CRM-07, BO-02)."""
    from datetime import datetime as dt
    from datetime import timedelta

    end = dt.combine(time.business_date() + timedelta(days=1), dt.min.time(), tzinfo=time.BUSINESS_TZ)
    return [f for f in follow_ups_for(user, due_before=end) if f.status == FollowUpStatus.TODO]


def interactions(
    *, user, party_id: UUID | None = None, lead_id: UUID | None = None, inquiry_id: UUID | None = None
) -> list[InteractionView]:
    """Interactions visibles : celles d'une demande ou d'un prospect visibles, ou d'un tiers."""
    qs = Interaction.objects.select_related("author")
    if inquiry_id:
        selectors.inquiries_visible_to(user).get(pk=inquiry_id)
        qs = qs.filter(Q(inquiry_id=inquiry_id) | Q(lead__inquiries__id=inquiry_id))
    elif lead_id:
        selectors.leads_visible_to(user).get(pk=lead_id)
        qs = qs.filter(lead_id=lead_id)
    elif party_id and user.has_perm("crm.view_lead"):
        qs = qs.filter(party_id=party_id)
    else:
        return []
    return [
        InteractionView(i.pk, i.get_kind_display(), i.content, i.author.get_full_name(), i.occurred_at)
        for i in qs.distinct()[:200]
    ]


def assignees() -> list[UUID]:
    return assignable_user_ids()


# --- Indicateurs (SPEC §9.6) ------------------------------------------------------------------


def inquiry_funnel(since: datetime, until: datetime) -> tuple[int, int]:
    """Cohorte des demandes reçues : (reçues hors indésirables, converties en prospect gagné)."""
    cohort = Inquiry.objects.filter(created_at__gte=since, created_at__lt=until).exclude(
        outcome=InquiryOutcome.SPAM
    )
    won = cohort.filter(outcome=InquiryOutcome.CONVERTED, lead__status=LeadStatus.WON).count()
    return cohort.count(), won


def first_response_delays(since: datetime, until: datetime) -> list[float]:
    """Délais de première réponse (heures) des demandes reçues dans la période et déjà traitées."""
    rows = Inquiry.objects.filter(
        created_at__gte=since, created_at__lt=until, first_response_at__isnull=False
    ).values_list("created_at", "first_response_at")
    return [(r - c).total_seconds() / 3600 for c, r in rows]


__all__ = [
    "first_response_delays",
    "inquiry_funnel",
    "FollowUpStatus",
    "FollowUpView",
    "HistoryLine",
    "InquiryChannel",
    "InquiryKind",
    "InquiryOutcome",
    "InquiryStatus",
    "InquiryView",
    "InteractionKind",
    "InteractionView",
    "LeadStatus",
    "LeadView",
    "assign_inquiry",
    "assignees",
    "can_view_inquiries",
    "cancel_follow_up",
    "close_inquiry",
    "complete_follow_up",
    "convert_inquiry",
    "create_lead",
    "escalated_inquiries_count",
    "follow_ups_due_today",
    "follow_ups_for",
    "get_inquiry",
    "inquiries_for",
    "inquiries_for_party",
    "inquiry_deadline",
    "inquiry_for",
    "inquiry_history",
    "interactions",
    "is_sales_manager",
    "lead_for",
    "lead_history",
    "leads_for",
    "lose_lead",
    "open_leads_value",
    "import_client",
    "record_interaction",
    "reopen_lead",
    "schedule_follow_up",
    "submit_inquiry",
    "unassigned_inquiries_count",
    "update_lead",
]
