"""Admin Django : référentiels seulement, flux sensibles en lecture seule (ADR-007)."""

from django.contrib import admin

from apps.core.models import AuditEntry, OutboxEvent


class ReadOnlyAdmin(admin.ModelAdmin):
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(AuditEntry)
class AuditEntryAdmin(ReadOnlyAdmin):
    list_display = ("at", "action", "actor", "entity_type", "entity_id", "request_id")
    list_filter = ("action",)
    search_fields = ("entity_id", "request_id")


@admin.register(OutboxEvent)
class OutboxEventAdmin(ReadOnlyAdmin):
    list_display = ("occurred_at", "name", "attempts", "processed_at", "quarantined_at")
    list_filter = ("name",)
