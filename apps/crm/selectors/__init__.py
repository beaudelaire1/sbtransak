"""Lectures du module `crm`. La visibilité suit SPEC CRM-09."""

from django.db.models import Q, QuerySet

from apps.crm.models import FollowUp, Inquiry, Interaction, Lead

MANAGER_PERM = "crm.view_all_inquiries"  # « le responsable commercial voit tout »


def is_manager(user) -> bool:
    return user.has_perm(MANAGER_PERM)


def inquiries_visible_to(user) -> QuerySet[Inquiry]:
    """Un commercial voit les siennes et les non attribuées ; le responsable voit tout (SPEC CRM-09)."""
    qs = Inquiry.objects.select_related("party", "assigned_to")
    if not user.has_perm("crm.view_inquiry"):
        return qs.none()
    if is_manager(user):
        return qs
    return qs.filter(Q(assigned_to=user) | Q(assigned_to__isnull=True))


def leads_visible_to(user) -> QuerySet[Lead]:
    qs = Lead.objects.select_related("party", "assigned_to")
    if not user.has_perm("crm.view_lead"):
        return qs.none()
    return qs if is_manager(user) else qs.filter(assigned_to=user)


def follow_ups_visible_to(user) -> QuerySet[FollowUp]:
    qs = FollowUp.objects.select_related("party", "assigned_to", "lead")
    if not user.has_perm("crm.view_lead"):
        return qs.none()
    return qs if is_manager(user) else qs.filter(assigned_to=user)


def interactions_for_party(party_id) -> QuerySet[Interaction]:
    return Interaction.objects.filter(party_id=party_id).select_related("author")
