"""Façade publique du module `notifications`."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from apps.notifications import selectors
from apps.notifications.services.read_state import mark_all_read, mark_read
from apps.notifications.services.resend_email import resend_email


@dataclass(frozen=True, slots=True)
class NotificationView:
    id: UUID
    kind: str
    level: str
    title: str
    body: str
    link: str
    created_at: datetime
    is_read: bool


@dataclass(frozen=True, slots=True)
class EmailView:
    id: UUID
    to: str
    template: str
    status: str
    status_label: str
    attempts: int
    error: str
    created_at: datetime
    sent_at: datetime | None


def notifications_for(user_id: UUID, *, limit: int = 50) -> list[NotificationView]:
    return [
        NotificationView(
            id=n.pk,
            kind=n.kind,
            level=n.level,
            title=n.title,
            body=n.body,
            link=n.link,
            created_at=n.created_at,
            is_read=n.read_at is not None,
        )
        for n in selectors.notifications_for(user_id)[:limit]
    ]


def unread_count(user_id: UUID) -> int:
    return selectors.unread_count(user_id)


def email_stats() -> dict[str, int]:
    return selectors.email_stats()


def recent_emails(*, status: str | None = None, limit: int = 100) -> list[EmailView]:
    return [
        EmailView(
            id=m.pk,
            to=m.to,
            template=m.template,
            status=m.status,
            status_label=m.get_status_display(),
            attempts=m.attempts,
            error=m.error,
            created_at=m.created_at,
            sent_at=m.sent_at,
        )
        for m in selectors.recent_emails(status=status)[:limit]
    ]


__all__ = [
    "EmailView",
    "NotificationView",
    "email_stats",
    "mark_all_read",
    "mark_read",
    "notifications_for",
    "recent_emails",
    "resend_email",
    "unread_count",
]
