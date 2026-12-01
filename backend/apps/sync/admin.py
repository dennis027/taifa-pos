from django.contrib import admin

from .models import SyncAlert, SyncInboundEvent


@admin.register(SyncInboundEvent)
class SyncInboundEventAdmin(admin.ModelAdmin):
    list_display = ("received_at", "device", "device_seq", "type", "status", "actor")
    list_filter = ("status", "type", "device")
    search_fields = ("event_id",)

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(SyncAlert)
class SyncAlertAdmin(admin.ModelAdmin):
    list_display = ("created_at", "branch", "kind", "severity", "message", "resolved")
    list_filter = ("branch", "kind", "severity", "resolved")
