from decimal import Decimal

import pytest
from django.urls import reverse

from apps.core.models import AuditEntry, DecisionGate
from apps.crm.models import Inquiry
from apps.parties.models import Party
from conftest import make_staff

pytestmark = pytest.mark.django_db


def _inquiry(**extra):
    party = Party.objects.create(first_name="Jo", last_name="Client", phone="+594694000000")
    return Inquiry.objects.create(kind="CONTACT", channel="WEB", party=party, message="Bonjour", **extra)


def test_dashboard_lists_pending_gates(client, direction):
    client.force_login(direction)
    response = client.get(reverse("backoffice:dashboard"))
    assert response.status_code == 200
    assert "Décisions métier en attente" in response.content.decode()


def test_direction_decides_a_gate_with_htmx(client, direction):
    client.force_login(direction)
    gate = DecisionGate.objects.get(code="D-06")
    response = client.post(
        reverse("backoffice:gate_decide", args=["D-06"]),
        {"decision": "Retrait et livraison sur l'île de Cayenne.", "version": gate.version},
        headers={"HX-Request": "true"},
    )
    assert response.status_code == 200
    body = response.content.decode()
    assert 'id="gate-D-06"' in body and "Tranchée" in body and "<html" not in body
    assert DecisionGate.objects.get(code="D-06").status == "DECIDED"


def test_empty_decision_is_422(client, direction):
    client.force_login(direction)
    response = client.post(
        reverse("backoffice:gate_decide", args=["D-07"]),
        {"decision": " ", "version": 1},
        headers={"HX-Request": "true"},
    )
    assert response.status_code == 422


def test_commercial_cannot_open_settings_or_decide(client, commercial):
    client.force_login(commercial)
    assert client.get(reverse("backoffice:settings")).status_code == 403
    response = client.post(reverse("backoffice:gate_decide", args=["D-01"]), {"decision": "x", "version": 1})
    assert response.status_code == 403
    assert not AuditEntry.objects.exists()


def test_settings_update_and_stale_version(client, direction):
    client.force_login(direction)
    page = client.get(reverse("backoffice:settings"))
    assert page.status_code == 200
    data = {
        "trade_name": "SB Transak Guyane",
        "tagline": "Votre transport, notre priorité",
        "area": "Guyane",
        "phones": "0694 00 00 00",
        "public_email": "contact@sbtransak.test",
        "inquiry_recipients": "",
        "business_hours_start": 8,
        "business_hours_end": 18,
        "business_days": ["0", "1", "2", "3", "4", "5"],
        "inquiry_escalation_hours": 4,
        "sold_vehicle_visible_days": 15,
        "quote_validity_days": 30,
        "online_allocation_hours": 48,
        "max_discount_percent": "10",
        "cash_limit_resident": "1000",
        "cash_limit_non_resident": "10000",
        "payment_terms": "Paiement à réception de facture.",
        "payment_due_days": 0,
        "tax_exemption_text": "TVA non applicable, art. 294 du CGI.",
        "late_penalty_text": "Pénalités de retard.",
        "legal_guarantee_text": "Garantie légale de conformité.",
        "version": 1,
    }
    response = client.post(reverse("backoffice:settings_update"), data, headers={"HX-Request": "true"})
    assert response.status_code == 200 and "Paramètres enregistrés" in response.content.decode()
    response = client.post(
        reverse("backoffice:settings_update"), data | {"city": "Kourou"}, headers={"HX-Request": "true"}
    )
    assert response.status_code == 422 and "modifiée par quelqu" in response.content.decode()


def test_inquiry_visibility_by_role(client, commercial):
    other = make_staff("autre@example.test", "COMMERCIAL")
    mine = _inquiry(assigned_to=commercial)
    _inquiry(assigned_to=other)
    _inquiry()
    client.force_login(commercial)
    response = client.get(reverse("backoffice:inquiries"))
    assert response.status_code == 200
    assert len(response.context["inquiries"]) == 2  # les siennes et les non attribuées (SPEC CRM-09)
    assert mine.pk in {i.id for i in response.context["inquiries"]}
    lead = make_staff("resp@example.test", "RESPONSABLE_COMMERCIAL")
    client.force_login(lead)
    assert len(client.get(reverse("backoffice:inquiries")).context["inquiries"]) == 3


def test_audit_log_permission(client, commercial, direction):
    client.force_login(commercial)
    assert client.get(reverse("backoffice:audit")).status_code == 403
    client.force_login(direction)
    assert client.get(reverse("backoffice:audit")).status_code == 200


def test_tax_rates_screen_saves_audits_and_guards(client, direction, commercial):
    from apps.core import api as core

    url = reverse("backoffice:settings_tax")
    client.force_login(commercial)
    assert client.post(url, {"standard": "8.5", "reduced": "2.1", "version": 1}).status_code == 403
    assert DecisionGate.objects.get(code="D-11").parameters == {}

    client.force_login(direction)
    page = client.get(reverse("backoffice:settings"))
    assert "Enregistrer les taux" in page.content.decode() and "art. 294 du CGI" in page.content.decode()
    version = core.tax_rates().version
    response = client.post(url, {"standard": "8.5", "reduced": "2.1", "version": version})
    assert response.status_code == 302
    assert core.tax_parameters()["rates"] == {"STANDARD": "8.50", "REDUCED": "2.10", "EXEMPT": "0"}
    assert AuditEntry.objects.filter(action="decision_gate.tax_rates", actor=direction).exists()

    stale = client.post(url, {"standard": "5", "reduced": "0", "version": version})
    assert stale.status_code == 422 and "modifiée par quelqu" in stale.content.decode()
    out_of_range = client.post(url, {"standard": "120", "reduced": "0", "version": core.tax_rates().version})
    assert out_of_range.status_code == 422
    assert core.tax_rates().standard == Decimal("8.50")
