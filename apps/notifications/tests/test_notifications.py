from uuid import uuid4

import pytest
from django.core import mail

from apps.core import time
from apps.core.events import MAX_ATTEMPTS, dispatch_pending
from apps.core.models import OutboxEvent
from apps.notifications import api
from apps.notifications.models import EmailMessage, Notification
from apps.notifications.services.notify import notify
from apps.notifications.services.queue_email import queue_email
from apps.notifications.services.send_email import send_email
from conftest import make_staff, make_user

pytestmark = pytest.mark.django_db


def test_notify_is_idempotent_and_internal_links_only(customer):
    assert notify(recipients=[customer.pk], kind="t", title="Bonjour", dedup_key="k1") == 1
    assert notify(recipients=[customer.pk], kind="t", title="Bonjour", dedup_key="k1") == 0
    with pytest.raises(ValueError):
        notify(recipients=[customer.pk], kind="t", title="x", link="https://evil.example", dedup_key="k2")


def test_mark_read_is_scoped_to_recipient(customer):
    other = make_user("autre@example.test")
    notify(recipients=[customer.pk], kind="t", title="Pour le client", dedup_key="k")
    n = Notification.objects.get()
    assert api.mark_read(user_id=other.pk, notification_id=n.pk) is False
    assert api.unread_count(customer.pk) == 1
    assert api.mark_read(user_id=customer.pk, notification_id=n.pk) is True
    assert api.unread_count(customer.pk) == 0


def test_quarantine_raises_alert_to_super_admins(django_capture_on_commit_callbacks):
    admin = make_staff("root@example.test", "SUPER_ADMIN")
    admin.is_superuser = True
    admin.save()
    now = time.now()
    event = OutboxEvent.objects.create(
        name="tests.unhandled_failure.v1",
        payload={},
        occurred_at=now,
        available_at=now,
        attempts=MAX_ATTEMPTS - 1,
    )
    from apps.core.events import subscribe

    @subscribe("tests.unhandled_failure.v1")
    def boom(payload, event_id):
        raise RuntimeError("panne")

    dispatch_pending()  # 8e essai : quarantaine et événement d'alerte
    event.refresh_from_db()
    assert event.quarantined_at is not None
    with django_capture_on_commit_callbacks(execute=True):
        dispatch_pending()  # distribue l'alerte
    alert = Notification.objects.get(recipient=admin)
    assert alert.level == "ALERT" and alert.link == "/gestion/supervision/"
    assert EmailMessage.objects.get(template="ops_quarantine").to == "root@example.test"


def test_branded_email_escapes_user_content(settings):
    settings.SITE_URL = "https://sbtransak.test"
    msg = queue_email(
        to="a@example.test",
        template="inquiry_team",
        dedup_key=str(uuid4()),
        context={
            "kind_label": "Contact",
            "subject": "Objet",
            "message": "<script>alert(1)</script>",
            "party_name": "Léa",
            "party_email": "a@example.test",
            "party_phone": "",
            "inquiry_id": "x",
        },
    )
    assert send_email(str(msg.pk)) == "SENT"
    sent = mail.outbox[-1]
    html = sent.alternatives[0][0]
    assert "<script>" not in html and "&lt;script&gt;" in html
    assert "#D6A53A" in html and "SB <span" in html and "https://sbtransak.test" in html
    assert "<script>alert(1)</script>" in sent.body  # texte brut, non échappé
    assert "Si le bouton ne fonctionne pas" in html


def test_failed_send_is_logged_then_resent(ctx_for, settings, django_capture_on_commit_callbacks):
    settings.EMAIL_CONFIGURED = False
    msg = queue_email(
        to="a@example.test",
        template="inquiry_ack",
        dedup_key="d",
        context={
            "kind_label": "Contact",
            "subject": "",
            "message": "m",
            "party_name": "L",
            "party_email": "",
            "party_phone": "",
            "inquiry_id": "x",
        },
    )
    assert send_email(str(msg.pk)) == "FAILED"
    msg.refresh_from_db()
    assert "IntegrationNotConfigured" in msg.error
    settings.EMAIL_CONFIGURED = True
    admin = make_staff("root@example.test", "SUPER_ADMIN")
    with django_capture_on_commit_callbacks(execute=True):
        api.resend_email(ctx_for(admin), message_id=msg.pk)
    msg.refresh_from_db()
    assert msg.status == "SENT" and msg.attempts == 2


def test_operations_check_alerts_super_admins_once_per_hour(django_capture_on_commit_callbacks):
    from datetime import timedelta

    from apps.core.operations import OPS_ALERT_EVENT, check_operations

    admin = make_staff("ops@example.test", "SUPER_ADMIN")
    admin.is_superuser = True
    admin.save()
    assert check_operations() == []  # rien à signaler : aucune alerte
    late = time.now() - timedelta(minutes=10)
    OutboxEvent.objects.create(
        name="tests.nobody_listens.v1", payload={}, occurred_at=late, available_at=late
    )
    issues = check_operations()
    assert [i.code for i in issues] == ["outbox_lag"]
    check_operations()  # même constat dans la même heure : pas de doublon
    assert OutboxEvent.objects.filter(name=OPS_ALERT_EVENT).count() == 1
    with django_capture_on_commit_callbacks(execute=True):
        dispatch_pending()
    alert = Notification.objects.get(recipient=admin, kind="core.ops_alert")
    assert alert.level == "ALERT"
    assert EmailMessage.objects.filter(to="ops@example.test", template="ops_alert").exists()
    msg = EmailMessage.objects.get(template="ops_alert")
    send_email(str(msg.pk))
    sent = mail.outbox[-1]
    assert sent.subject.startswith("[Exploitation] Alerte : ")
    assert "Ouvrir la supervision" in sent.alternatives[0][0]
