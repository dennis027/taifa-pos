from django.contrib import admin, messages

from .devices import issue_registration_code
from .models import Branch, Department, Device, Organization, StockLocation


@admin.register(Organization)
class OrganizationAdmin(admin.ModelAdmin):
    list_display = ("name", "kra_pin", "vat_registered")


class DepartmentInline(admin.TabularInline):
    model = Department
    extra = 0


@admin.register(Branch)
class BranchAdmin(admin.ModelAdmin):
    list_display = ("code", "name", "organization", "business_day_cutoff", "is_active")
    inlines = [DepartmentInline]


@admin.register(StockLocation)
class StockLocationAdmin(admin.ModelAdmin):
    list_display = ("name", "branch", "department", "kind", "allows_sales", "is_active")
    list_filter = ("branch", "kind")
    exclude = ("branch",)


@admin.action(description="Issue registration code (valid 24h)")
def issue_code(modeladmin, request, queryset):
    for device in queryset:
        code = issue_registration_code(device)
        messages.success(request, f"{device}: registration code {code}")


@admin.action(description="Revoke device")
def revoke(modeladmin, request, queryset):
    queryset.update(status=Device.Status.REVOKED, token_hash="")


@admin.register(Device)
class DeviceAdmin(admin.ModelAdmin):
    list_display = ("code", "name", "branch", "kind", "status", "registration_code", "last_seen_at",
                    "last_device_seq")
    list_filter = ("branch", "status", "kind")
    readonly_fields = ("token_hash", "registration_code", "registration_expires_at", "last_seen_at",
                       "last_device_seq", "status")
    actions = [issue_code, revoke]
