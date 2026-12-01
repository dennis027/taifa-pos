from django.contrib import admin

from .models import AuditLog


@admin.register(AuditLog)
class AuditLogAdmin(admin.ModelAdmin):
    list_display = ("occurred_at", "branch", "user", "device", "action", "entity_type", "entity_id", "reason")
    list_filter = ("branch", "action", "entity_type")
    search_fields = ("entity_id", "reference", "reason")
    date_hierarchy = "occurred_at"

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def has_add_permission(self, request):
        return False
