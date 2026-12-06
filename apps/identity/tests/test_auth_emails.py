import pytest
from django.core import mail
from django.urls import reverse

pytestmark = pytest.mark.django_db


def test_signup_verification_email_is_branded_and_french(client, django_capture_on_commit_callbacks):
    with django_capture_on_commit_callbacks(execute=True):
        client.post(
            reverse("account_signup"),
            {
                "email": "nouveau@example.test",
                "password1": "Un-Mot-De-Passe-2026",
                "password2": "Un-Mot-De-Passe-2026",
            },
        )
    assert len(mail.outbox) == 1
    msg = mail.outbox[0]
    assert msg.subject.endswith("· SB Transak Guyane")
    html = msg.alternatives[0][0]
    assert "#D6A53A" in html and "Confirmer mon adresse" in html
    assert "Bonjour" in msg.body


def test_password_reset_email_is_branded(client, customer, django_capture_on_commit_callbacks):
    with django_capture_on_commit_callbacks(execute=True):
        client.post(reverse("account_reset_password"), {"email": customer.email})
    html = mail.outbox[0].alternatives[0][0]
    assert "Choisir un mot de passe" in html
