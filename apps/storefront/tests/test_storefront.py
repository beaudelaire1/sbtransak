import pytest
from django.core import mail
from django.urls import reverse

from apps.core.models import AuditEntry, BusinessSettings, OutboxEvent
from apps.crm.models import Inquiry
from apps.notifications.models import EmailMessage
from apps.parties.models import Party

pytestmark = pytest.mark.django_db

VALID = {
    "first_name": "Léa",
    "last_name": "Martin",
    "phone": "0694 12 34 56",
    "email": "lea@example.test",
    "subject": "vehicule",
    "message": "Je cherche une Mercedes Classe A.",
    "consent": "on",
    "website": "",
}


def test_home_renders_with_strict_csp(client):
    response = client.get("/")
    assert response.status_code == 200
    csp = response["Content-Security-Policy"]
    assert "script-src 'self'" in csp and "unsafe" not in csp and "style-src 'self';" in csp
    html = response.content.decode()
    assert "Roulez" in html and "<script>" not in html and "style=" not in html
    assert "alpine-csp-3.17.6.min.js" in html and "htmx-2.0.11.min.js" in html


def test_contact_prefills_subject(client):
    response = client.get(reverse("storefront:contact"), {"sujet": "piece"})
    assert response.status_code == 200
    assert 'value="piece" selected' in response.content.decode()


def test_contact_creates_inquiry_party_audit_event_and_emails(client, django_capture_on_commit_callbacks):
    BusinessSettings.objects.update(inquiry_recipients=["commercial@sbtransak.test"])
    with django_capture_on_commit_callbacks(execute=True):
        response = client.post(reverse("storefront:contact"), VALID, headers={"HX-Request": "true"})
    assert response.status_code == 200 and "Merci" in response.content.decode()
    inquiry = Inquiry.objects.get()
    assert inquiry.kind == "CONTACT" and inquiry.channel == "WEB" and inquiry.status == "NEW"
    assert inquiry.subject == "Une recherche de véhicule"
    assert inquiry.consent_snapshot["accepted"] is True
    party = Party.objects.get()
    assert party.phone == "+594694123456" and party.email == "lea@example.test"
    assert AuditEntry.objects.filter(action="inquiry.receive").exists()
    event = OutboxEvent.objects.get(name="crm.inquiry_received.v1")
    assert event.processed_at is not None
    assert sorted(m.to for m in EmailMessage.objects.all()) == [
        "commercial@sbtransak.test",
        "lea@example.test",
    ]
    assert set(EmailMessage.objects.values_list("status", flat=True)) == {"SENT"}
    assert sorted(m.to[0] for m in mail.outbox) == ["commercial@sbtransak.test", "lea@example.test"]
    ack = next(m for m in mail.outbox if m.to == ["lea@example.test"])
    assert ack.subject.endswith("Nous avons bien reçu votre demande")
    assert "&#x27;" not in ack.body  # texte brut non échappé


def test_second_inquiry_reuses_party_by_phone(client):
    client.post(reverse("storefront:contact"), VALID)
    client.post(reverse("storefront:contact"), VALID | {"email": "", "phone": "+594 694 12 34 56"})
    assert Inquiry.objects.count() == 2 and Party.objects.count() == 1


def test_contact_without_htmx_redirects_with_message(client):
    response = client.post(reverse("storefront:contact"), VALID, follow=True)
    assert response.redirect_chain[-1][0] == reverse("storefront:contact")
    assert "bien été transmise" in response.content.decode()


def test_invalid_form_returns_422_fragment(client):
    response = client.post(
        reverse("storefront:contact"), VALID | {"phone": "12"}, headers={"HX-Request": "true"}
    )
    assert response.status_code == 422
    body = response.content.decode()
    assert "Indiquez un numéro de téléphone valide." in body and "<html" not in body
    assert not Inquiry.objects.exists()


def test_honeypot_creates_nothing_but_looks_successful(client):
    response = client.post(
        reverse("storefront:contact"), VALID | {"website": "http://spam"}, headers={"HX-Request": "true"}
    )
    assert response.status_code == 200 and "Merci" in response.content.decode()
    assert not Inquiry.objects.exists()


def test_rate_limit(client):
    for _ in range(5):
        client.post(reverse("storefront:contact"), VALID | {"phone": "12"})
    response = client.post(reverse("storefront:contact"), VALID, headers={"HX-Request": "true"})
    assert response.status_code == 429


def test_custom_404(client):
    response = client.get("/nexiste-pas/")
    assert response.status_code == 404 and "Page introuvable" in response.content.decode()


def test_auth_pages_use_site_layout(client):
    response = client.get(reverse("account_login"))
    assert response.status_code == 200
    html = response.content.decode()
    assert "prose-auth" in html and "SB <b>TRANSAK</b>" in html


def test_account_requires_login(client, customer):
    assert client.get("/compte/").status_code == 302
    client.force_login(customer)
    assert client.get("/compte/").status_code == 200
    assert client.get("/compte/securite/").status_code == 200
