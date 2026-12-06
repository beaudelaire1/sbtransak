"""Admin du module `reporting` : lecture seule (les instantanés sont calculés, jamais saisis)."""

from django.contrib import admin

from apps.reporting.models import KpiSnapshot


@admin.register(KpiSnapshot)
class KpiSnapshotAdmin(admin.ModelAdmin):
    list_display = ("date", "metric", "dimension", "value")
    list_filter = ("metric",)
    date_hierarchy = "date"

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
