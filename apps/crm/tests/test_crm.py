"""CRM : demandes, attribution, escalade, prospects, interactions, relances (SPEC §5.10, §7.11, §7.12)."""

from datetime import datetime, timedelta
from decimal import Decimal

import pytest
from django.core.exceptions import PermissionDenied

from apps.core import time
from apps.core.errors import BusinessRuleViolation, InvalidTransition
from apps.core.models import AuditEntry, BusinessSettings, OutboxEvent
from apps.core.usecase import UseCaseContext
from apps.crm import api
from apps.crm.domain.business_hours import add_business_hours
from apps.crm.models import FollowUp, Inquiry, Lead
from apps.crm.tasks import escalate_inquiries, remind_follow_ups
from apps.notifications.models import Notification
from conftest import make_staff

pytestmark = pytest.mark.django_db
CAYENNE = time.BUSINESS_TZ


def submit(**extra) -> Inquiry:
    data = {
        "kind": "INFORMATION",
        "channel": "WEB",
        "first_name": "Léa",
        "last_name": "Martin",
        "email": "lea@example.test",
        "phone": "0694123456",
        "subject": "Clio",
        "message": "Toujours disponible ?",
        "consent_text": "J'accepte.",
    } | extra
    return api.submit_inquiry(UseCaseContext(ip="127.0.0.1"), **data)


@pytest.fixture
def manager(db):
    return make_staff("rc@example.test", "RESPONSABLE_COMMERCIAL")


@pytest.fixture
def other(db):
    return make_staff("autre@example.test", "COMMERCIAL")


def test_business_hours_skip_nights_and_sundays():
    days = (0, 1, 2, 3, 4, 5)
    friday_17 = datetime(2026, 12, 4, 17, 0, tzinfo=CAYENNE)
    assert add_business_hours(friday_17, 4, open_hour=8, close_hour=18, days=days) == datetime(
        2026, 12, 5, 11, 0, tzinfo=CAYENNE
    )
    saturday_17 = datetime(2026, 12, 5, 17, 0, tzinfo=CAYENNE)  # dimanche fermé → lundi
    assert add_business_hours(saturday_17, 4, open_hour=8, close_hour=18, days=days) == datetime(
        2026, 12, 7, 11, 0, tzinfo=CAYENNE
    )
    night = datetime(2026, 12, 2, 22, 30, tzinfo=CAYENNE)
    assert add_business_hours(night, 2, open_hour=8, close_hour=18, days=days) == datetime(
        2026, 12, 3, 10, 0, tzinfo=CAYENNE
    )


def test_round_robin_assignment_when_enabled(commercial, other):
    BusinessSettings.objects.update(inquiry_auto_assign=True)
    first = submit()
    submit(), submit()
    assignees = [i.assigned_to_id for i in Inquiry.objects.order_by("created_at")]
    assert set(assignees[:2]) == {commercial.pk, other.pk}
    assert assignees[2] == assignees[0]
    assert all(i.status == "ASSIGNED" for i in Inquiry.objects.all())
    assert OutboxEvent.objects.filter(name="crm.inquiry_assigned.v1").count() == 3
    assert first.status_changes.get().reason.startswith("Attribution automatique")


def test_manual_mode_leaves_inquiry_unassigned(commercial):
    inquiry = submit()
    assert inquiry.assigned_to_id is None and inquiry.status == "NEW"


def test_visibility_commercial_sees_own_and_unassigned_manager_sees_all(commercial, other, manager, ctx_for):
    mine, theirs, free = submit(), submit(), submit()
    api.assign_inquiry(ctx_for(commercial), inquiry_id=mine.pk, user_id=commercial.pk)
    api.assign_inquiry(ctx_for(manager), inquiry_id=theirs.pk, user_id=other.pk)
    visible = {i.id for i in api.inquiries_for(commercial)}
    assert visible == {mine.pk, free.pk}
    assert {i.id for i in api.inquiries_for(manager)} == {mine.pk, theirs.pk, free.pk}
    with pytest.raises(Inquiry.DoesNotExist):
        api.inquiry_for(commercial, theirs.pk)
    with pytest.raises(Inquiry.DoesNotExist):  # pas d'action hors périmètre
        api.close_inquiry(ctx_for(commercial), inquiry_id=theirs.pk, outcome="ANSWERED")


def test_commercial_can_only_take_inquiry_for_self(commercial, other, ctx_for):
    inquiry = submit()
    with pytest.raises(BusinessRuleViolation):
        api.assign_inquiry(ctx_for(commercial), inquiry_id=inquiry.pk, user_id=other.pk)


def test_users_without_crm_permission_are_refused(ctx_for):
    stock = make_staff("stock@example.test", "GESTIONNAIRE_STOCK")
    inquiry = submit()
    assert api.inquiries_for(stock) == []
    with pytest.raises(PermissionDenied):
        api.assign_inquiry(ctx_for(stock), inquiry_id=inquiry.pk, user_id=stock.pk)
    with pytest.raises(PermissionDenied):
        api.create_lead(ctx_for(stock), party_id=inquiry.party_id, title="x")


def test_first_interaction_moves_to_in_progress_and_stops_escalation(commercial, ctx_for):
    inquiry = submit()
    api.record_interaction(
        ctx_for(commercial), inquiry_id=inquiry.pk, kind="CALL", content="Rappelée, RDV samedi."
    )
    inquiry.refresh_from_db()
    assert inquiry.status == "IN_PROGRESS" and inquiry.assigned_to_id == commercial.pk
    assert inquiry.first_response_at is not None
    assert [h.to_status for h in api.inquiry_history(commercial, inquiry.pk)] == ["ASSIGNED", "IN_PROGRESS"]
    assert len(api.interactions(user=commercial, inquiry_id=inquiry.pk)) == 1


def test_close_requires_outcome_and_converted_requires_lead(commercial, ctx_for):
    inquiry = submit()
    with pytest.raises(BusinessRuleViolation):
        api.close_inquiry(ctx_for(commercial), inquiry_id=inquiry.pk, outcome="")
    with pytest.raises(BusinessRuleViolation):
        api.close_inquiry(ctx_for(commercial), inquiry_id=inquiry.pk, outcome="CONVERTED")
    api.close_inquiry(ctx_for(commercial), inquiry_id=inquiry.pk, outcome="SPAM")
    inquiry.refresh_from_db()
    assert inquiry.status == "CLOSED" and inquiry.outcome == "SPAM"
    with pytest.raises(InvalidTransition):
        inquiry.transition_to("IN_PROGRESS", ctx=ctx_for(commercial))


def test_escalation_after_business_hours_delay(commercial, manager, django_capture_on_commit_callbacks):
    inquiry = submit()
    created = datetime(2026, 12, 4, 17, 0, tzinfo=CAYENNE)  # vendredi 17 h → échéance samedi 11 h
    Inquiry.objects.filter(pk=inquiry.pk).update(created_at=created)
    time_now = time.now
    try:
        time.now = lambda: datetime(2026, 12, 5, 10, 59, tzinfo=CAYENNE)
        assert escalate_inquiries.call() == 0
        time.now = lambda: datetime(2026, 12, 5, 11, 1, tzinfo=CAYENNE)
        with django_capture_on_commit_callbacks(execute=True):
            assert escalate_inquiries.call() == 1
        assert escalate_inquiries.call() == 0  # une seule fois
    finally:
        time.now = time_now
    alert = Notification.objects.get(kind="crm.inquiry_escalated")
    assert alert.recipient_id == manager.pk and alert.level == "ALERT"
    assert api.escalated_inquiries_count(manager) == 1


def test_convert_inquiry_to_lead_then_lose_and_reopen(commercial, ctx_for):
    inquiry = submit()
    lead = api.convert_inquiry(
        ctx_for(commercial), inquiry_id=inquiry.pk, title="Clio V pour juin", estimated_value=Decimal("15900")
    )
    inquiry.refresh_from_db()
    assert inquiry.status == "CLOSED" and inquiry.outcome == "CONVERTED" and inquiry.lead_id == lead.pk
    assert lead.assigned_to_id == commercial.pk and lead.party_id == inquiry.party_id
    follow_up = api.schedule_follow_up(
        ctx_for(commercial), lead_id=lead.pk, due_at=time.now() + timedelta(days=2)
    )
    with pytest.raises(BusinessRuleViolation):
        api.lose_lead(ctx_for(commercial), lead_id=lead.pk, reason="  ")
    api.lose_lead(ctx_for(commercial), lead_id=lead.pk, reason="Achat ailleurs")
    lead.refresh_from_db()
    follow_up.refresh_from_db()
    assert lead.status == "LOST" and lead.closed_at and follow_up.status == "CANCELLED"
    api.reopen_lead(ctx_for(commercial), lead_id=lead.pk)
    lead.refresh_from_db()
    assert lead.status == "OPEN" and lead.lost_reason == "" and lead.closed_at is None
    assert AuditEntry.objects.filter(action="crm.lead.reopen").exists()


def test_lead_won_automatically_on_order_confirmed(commercial, ctx_for):
    from apps.core.events import dispatch_pending

    inquiry = submit()
    lead = api.create_lead(ctx_for(commercial), party_id=inquiry.party_id, title="Pneus")
    now = time.now()
    OutboxEvent.objects.create(
        name="sales.order_confirmed.v1",
        payload={"order_id": "x", "order_number": "CMD-2026-000001", "lead_id": str(lead.pk)},
        occurred_at=now,
        available_at=now,
    )
    dispatch_pending()
    lead.refresh_from_db()
    assert lead.status == "WON" and lead.closed_at is not None
    assert lead.status_changes.get().actor is None


def test_lead_visibility_and_reassignment(commercial, other, manager, ctx_for):
    party_id = submit().party_id
    lead = api.create_lead(ctx_for(commercial), party_id=party_id, title="Hilux")
    assert [x.id for x in api.leads_for(other)] == []
    with pytest.raises(Lead.DoesNotExist):
        api.lose_lead(ctx_for(other), lead_id=lead.pk, reason="x")
    with pytest.raises(BusinessRuleViolation):
        api.create_lead(ctx_for(commercial), party_id=party_id, title="Autre", assigned_to_id=other.pk)
    api.update_lead(
        ctx_for(manager),
        lead_id=lead.pk,
        expected_version=lead.version,
        title="Hilux 2024",
        estimated_value=None,
        assigned_to_id=other.pk,
    )
    assert [x.title for x in api.leads_for(other)] == ["Hilux 2024"]
    assert api.leads_for(commercial) == []


def test_follow_up_reminder_notifies_once(commercial, ctx_for, django_capture_on_commit_callbacks):
    party_id = submit().party_id
    follow_up = api.schedule_follow_up(
        ctx_for(commercial), party_id=party_id, due_at=time.now() - timedelta(minutes=5), notes="Rappeler"
    )
    assert [f.id for f in api.follow_ups_due_today(commercial)] == [follow_up.pk]
    with django_capture_on_commit_callbacks(execute=True):
        assert remind_follow_ups.call() == 1
    assert remind_follow_ups.call() == 0
    assert Notification.objects.get(kind="crm.follow_up_due").recipient_id == commercial.pk
    api.complete_follow_up(ctx_for(commercial), follow_up_id=follow_up.pk)
    assert FollowUp.objects.get().status == "DONE" and api.follow_ups_due_today(commercial) == []


def test_interaction_cannot_be_in_the_future(commercial, ctx_for):
    party_id = submit().party_id
    with pytest.raises(BusinessRuleViolation):
        api.record_interaction(
            ctx_for(commercial),
            party_id=party_id,
            kind="NOTE",
            content="x",
            occurred_at=time.now() + timedelta(hours=1),
        )
