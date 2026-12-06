from apps.core import time
from apps.core.models import AccessLogEntry
from apps.core.usecase import UseCaseContext


def record_access(ctx: UseCaseContext, *, resource_type: str, resource_id: str, purpose: str) -> None:
    """Trace la consultation d'une donnée sensible (registre, justificatif d'identité)."""
    AccessLogEntry.objects.create(
        actor=ctx.actor, resource_type=resource_type, resource_id=resource_id, purpose=purpose, at=time.now()
    )
