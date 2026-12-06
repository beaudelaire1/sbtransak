from django.db.models import Q

from apps.parties.domain.phone import normalize_phone
from apps.parties.models import Party


def match_or_create_party(*, first_name: str, last_name: str, email: str, phone: str) -> tuple[Party, bool]:
    """Rattache à un tiers existant (e-mail ou téléphone identique) ou en crée un (SPEC CRM-02).

    À appeler dans la transaction d'un cas d'usage (pas de permission propre).
    """
    email = (email or "").strip().lower()
    phone = normalize_phone(phone)
    lookup = Q()
    if email:
        lookup |= Q(email__iexact=email)
    if phone:
        lookup |= Q(phone=phone)
    if lookup:
        existing = Party.objects.filter(lookup, archived_at__isnull=True).order_by("created_at").first()
        if existing is not None:
            return existing, False
    party = Party.objects.create(
        kind=Party.Kind.PERSON,
        first_name=first_name.strip(),
        last_name=last_name.strip(),
        email=email,
        phone=phone,
    )
    return party, True
