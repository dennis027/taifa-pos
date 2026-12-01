from django import forms
from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin

from .models import ApprovalRecord, LoginEvent, Permission, Role, RolePermission, User, UserBranchRole


class UserBranchRoleInline(admin.TabularInline):
    model = UserBranchRole
    extra = 1


class UserForm(forms.ModelForm):
    new_pin = forms.CharField(required=False, max_length=6, help_text="Set a new 4-6 digit POS PIN",
                              widget=forms.PasswordInput(render_value=False))

    class Meta:
        model = User
        fields = "__all__"

    def clean_new_pin(self):
        pin = self.cleaned_data.get("new_pin")
        if pin and not (pin.isdigit() and 4 <= len(pin) <= 6):
            raise forms.ValidationError("PIN must be 4-6 digits")
        return pin


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    form = UserForm
    list_display = ("username", "full_name", "organization", "is_active", "locked_until", "last_login")
    list_filter = ("is_active", "organization")
    fieldsets = BaseUserAdmin.fieldsets + (
        ("Taifa", {"fields": ("organization", "full_name", "phone", "new_pin", "failed_pin_attempts",
                              "locked_until")}),
    )
    inlines = [UserBranchRoleInline]

    def save_model(self, request, obj, form, change):
        pin = form.cleaned_data.get("new_pin")
        if pin:
            obj.set_pin(pin)
        super().save_model(request, obj, form, change)


class RolePermissionInline(admin.TabularInline):
    model = RolePermission
    extra = 0
    autocomplete_fields = ("permission",)


@admin.register(Role)
class RoleAdmin(admin.ModelAdmin):
    list_display = ("name", "organization")
    inlines = [RolePermissionInline]


@admin.register(Permission)
class PermissionAdmin(admin.ModelAdmin):
    list_display = ("code", "description")
    search_fields = ("code", "description")


@admin.register(LoginEvent)
class LoginEventAdmin(admin.ModelAdmin):
    list_display = ("occurred_at", "user", "username_attempted", "device", "method", "success", "reason", "ip")
    list_filter = ("success", "method")

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(ApprovalRecord)
class ApprovalRecordAdmin(admin.ModelAdmin):
    list_display = ("occurred_at", "permission_code", "requested_by", "approved_by", "approver_was_authorized",
                    "reason")
    list_filter = ("permission_code", "approver_was_authorized")

    def has_change_permission(self, request, obj=None):
        return False
