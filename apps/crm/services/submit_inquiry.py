from uuid import UUID

from apps.core import api as core
from apps.core.usecase import UseCaseContext, use_case
from apps.crm.events import InquiryAssigned, InquiryReceived
from apps.crm.models import Inquiry
from apps.crm.services.inquiries import next_commercial
from apps.parties import api as parties


@use_case(public=True, audit="inquiry.receive")
def submit_inquiry(
    ctx: UseCaseContext,
    *,
    kind: str,
    channel: str,
    first_name: str,
    last_name: str,
    email: str,
    phone: str,
    subject: str,
    message: str,
    consent_text: str,
    product_id: UUID | None = None,
) -> Inquiry:
    """Crée une demande depuis un formulaire public (SPEC CRM-01, CRM-02).

    Si l'attribution automatique est activée, la demande est confiée au commercial actif
    qui a reçu une demande le moins récemment (tourniquet, CRM-03).
    """
    party, created = parties.match_or_create_party(
        first_name=first_name, last_name=last_name, email=email, phone=phone
    )
    inquiry = Inquiry.objects.create(
        kind=kind,
        channel=channel,
        party_id=party.id,
        product_id=product_id,
        subject=subject.strip(),
        message=message.strip(),
        source_ip=ctx.ip,
        consent_snapshot={"text": consent_text, "accepted": True, "request_id": ctx.request_id},
    )
    assignee = next_commercial() if core.operating_settings().inquiry_auto_assign else None
    if assignee:
        inquiry.assigned_to_id = assignee
        inquiry.save(update_fields=["assigned_to", "updated_at"])
        inquiry.transition_to("ASSIGNED", ctx=ctx, reason="Attribution automatique (tourniquet)")
        ctx.emit(InquiryAssigned(inquiry_id=inquiry.pk, assigned_to_id=assignee, automatic=True))
    ctx.audit(inquiry, kind=kind, channel=channel, party_created=created, auto_assigned=bool(assignee))
    ctx.emit(InquiryReceived(inquiry_id=inquiry.pk, party_id=party.id, kind=kind, channel=channel))
    return inquiry
