from typing import Any

from django.db import transaction

from apps.core import settings_store
from apps.core.models import BusinessSettings
from apps.core.usecase import UseCaseContext, use_case

EDITABLE_FIELDS = (
    "trade_name",
    "legal_name",
    "tagline",
    "siret",
    "vat_number",
    "address_line",
    "postal_code",
    "city",
    "area",
    "phones",
    "public_email",
    "inquiry_recipients",
    "opening_hours",
    "business_hours_start",
    "business_hours_end",
    "business_days",
    "inquiry_escalation_hours",
    "inquiry_auto_assign",
    "sold_vehicle_visible_days",
    "quote_validity_days",
    "online_allocation_hours",
    "max_discount_percent",
    "payment_methods",
    "cash_limit_resident",
    "cash_limit_non_resident",
    "invoice_prefix",
    "deposit_prefix",
    "credit_note_prefix",
    "payment_terms",
    "payment_due_days",
    "late_penalty_text",
    "tax_exemption_text",
    "legal_guarantee_text",
)


@use_case(permission="core.manage_settings", audit="business_settings.update")
def update_business_settings(
    ctx: UseCaseContext, *, expected_version: int, values: dict[str, Any]
) -> BusinessSettings:
    obj, _ = BusinessSettings.objects.get_or_create(singleton=True)
    changed = {f: v for f, v in values.items() if f in EDITABLE_FIELDS and getattr(obj, f) != v}
    if not changed:
        return obj
    before = {f: getattr(obj, f) for f in changed}
    for f, v in changed.items():
        setattr(obj, f, v)
    obj.full_clean(exclude=["singleton"])
    obj.save_versioned(expected_version=expected_version, update_fields=list(changed))
    ctx.audit(obj, before=before, after=changed)
    transaction.on_commit(settings_store.invalidate)
    return obj
