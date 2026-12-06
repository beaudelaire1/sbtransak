import re

import pytest
from django.core import mail
from django.urls import reverse

from apps.core import time
from apps.core.models import AuditEntry, OutboxEvent
from apps.identity.models import User
from apps.notifications.models import Notification
from conftest import make_staff

pytestmark = pytest.mark.django_db


@pytest.fixture
def root(db):
    user = make_staff("root@example.test", "SUPER_ADMIN")
    user.is_superuser = user.is_staff = True
    user.save()
    return User.objects.get(pk=user.pk)


INVITE = {
    "first_name": "Noa",
    "last_name": "Vendeur",
    "email": "noa@example.test",
    "employee_reference": "com-007",
    "department": "Ventes",
    "roles": ["COMMERCIAL"],
}


def test_every_role_sees_its_dashboard(client):
    for i, role in enumerate(
        [
            "SUPER_ADMIN",
            "DIRECTION",
            "RESPONSABLE_COMMERCIAL",
            "COMMERCIAL",
            "GESTIONNAIRE_STOCK",
            "GESTIONNAIRE_CATALOGUE",
            "COMPTABILITE",
            "PREPARATEUR",
        ]
    ):
        client.force_login(make_staff(f"r{i}@example.test", role))
        response = client.get("/gestion/")
        assert response.status_code == 200, role
        html = response.content.decode()
        assert ("Supervision" in html) == (role == "SUPER_ADMIN")


def test_invite_creates_staff_and_sends_setup_link(
    client, root, django_capture_on_commit_callbacks, settings
):
    settings.SITE_URL = "https://sbtransak.test"
    client.force_login(root)
    with django_capture_on_commit_callbacks(execute=True):
        response = client.post(reverse("backoffice:staff_invite"), INVITE)
    assert response.status_code == 302
    user = User.objects.get(email="noa@example.test")
    assert not user.has_usable_password()
    assert user.staff_profile.employee_reference == "COM-007"
    assert list(user.groups.values_list("name", flat=True)) == ["COMMERCIAL"]
    assert AuditEntry.objects.filter(action="staff.invite").exists()
    invite = next(m for m in mail.outbox if m.to == ["noa@example.test"])
    link = re.search(r"https://sbtransak\.test/\S+", invite.body).group(0)
    assert "/compte/acces/password/reset/key/" in link
    # Le lien n'est jamais stocké en base
    from apps.notifications.models import EmailMessage

    assert "setup_url" not in EmailMessage.objects.get(template="staff_invite").context
    path = link.replace("https://sbtransak.test", "")
    client.logout()
    response = client.get(path, follow=True)
    assert response.status_code == 200 and "password1" in response.content.decode()


def test_invite_rejects_duplicate_and_super_admin_by_direction(client, root, direction):
    client.force_login(root)
    client.post(reverse("backoffice:staff_invite"), INVITE)
    response = client.post(reverse("backoffice:staff_invite"), INVITE, headers={"HX-Request": "true"})
    assert response.status_code == 422 and "existe déjà" in response.content.decode()
    client.force_login(direction)  # lecture seule sur les utilisateurs
    assert client.get(reverse("backoffice:staff")).status_code == 200
    assert (
        client.post(reverse("backoffice:staff_invite"), INVITE | {"email": "x@example.test"}).status_code
        == 403
    )


def test_deactivation_revokes_sessions_and_protects_last_admin(client, root, commercial):
    other = client.__class__()
    other.force_login(commercial)
    assert other.get("/gestion/").status_code == 200
    client.force_login(root)
    client.post(reverse("backoffice:staff_set_active", args=[commercial.pk]), {"active": "0"})
    assert other.get("/gestion/").status_code == 302  # session fermée immédiatement (IDN-06)
    commercial.refresh_from_db()
    assert not commercial.is_active and not commercial.staff_profile.is_active
    response = client.post(
        reverse("backoffice:staff_set_active", args=[root.pk]), {"active": "0"}, follow=True
    )
    assert "propre compte" in response.content.decode()
    root.refresh_from_db()
    assert root.is_active


def test_roles_update_and_last_super_admin_guard(client, root, commercial):
    client.force_login(root)
    url = reverse("backoffice:staff_detail", args=[commercial.pk])
    assert client.get(url).status_code == 200
    client.post(url, {"roles": ["RESPONSABLE_COMMERCIAL"], "department": "Ventes"})
    assert list(commercial.groups.values_list("name", flat=True)) == ["RESPONSABLE_COMMERCIAL"]
    response = client.post(
        reverse("backoffice:staff_detail", args=[root.pk]), {"roles": ["DIRECTION"], "department": ""}
    )
    assert response.status_code == 422
    assert (
        client.get(
            reverse("backoffice:staff_detail", args=["00000000-0000-7000-8000-000000000000"])
        ).status_code
        == 404
    )


def test_notification_center(client, commercial):
    from apps.notifications.services.notify import notify

    notify(
        recipients=[commercial.pk], kind="t", title="À rappeler", link="/gestion/demandes/", dedup_key="n1"
    )
    client.force_login(commercial)
    page = client.get(reverse("backoffice:notifications"))
    assert "À rappeler" in page.content.decode()
    assert 'aria-label="1 non lue(s)"' in client.get("/gestion/").content.decode()
    n = Notification.objects.get()
    response = client.post(
        reverse("backoffice:notification_read", args=[n.pk]), headers={"HX-Request": "true"}
    )
    assert response.status_code == 200 and response["HX-Trigger"] == "notifications-changed"
    assert "<html" not in response.content.decode()
    other = make_staff("autre@example.test", "COMMERCIAL")
    client.force_login(other)
    assert client.post(reverse("backoffice:notification_read", args=[n.pk])).status_code == 404


def test_supervision_requeue_and_permissions(client, root, direction):
    now = time.now()
    event = OutboxEvent.objects.create(
        name="tests.x.v1",
        payload={},
        occurred_at=now,
        available_at=now,
        attempts=8,
        quarantined_at=now,
        last_error="boom",
    )
    client.force_login(direction)
    assert client.get(reverse("backoffice:supervision")).status_code == 403
    client.force_login(root)
    page = client.get(reverse("backoffice:supervision"))
    assert page.status_code == 200 and "tests.x.v1" in page.content.decode()
    client.post(reverse("backoffice:supervision_requeue", args=[event.pk]))
    event.refresh_from_db()
    assert event.quarantined_at is None and event.attempts == 0
    assert AuditEntry.objects.filter(action="outbox.requeue").exists()


def test_audit_filters(client, root, direction, ctx_for):
    from apps.core import api as core

    core.decide_gate(ctx_for(direction), code="D-04", decision="Stripe au lot 3", expected_version=1)
    client.force_login(root)
    assert (
        "decision_gate.decide" in client.get(reverse("backoffice:audit"), {"q": "decision"}).content.decode()
    )
    assert (
        "decision_gate.decide"
        not in client.get(reverse("backoffice:audit"), {"actor": "personne@"}).content.decode()
    )


def test_account_notifications(client, customer):
    client.force_login(customer)
    assert client.get("/compte/notifications/").status_code == 200
