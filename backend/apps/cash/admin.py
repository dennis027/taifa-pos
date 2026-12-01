from django.contrib import admin

from .models import CashierShift, CashMovement, Expense


class CashMovementInline(admin.TabularInline):
    model = CashMovement
    extra = 0
    can_delete = False

    def has_change_permission(self, request, obj=None):
        return False

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(CashierShift)
class CashierShiftAdmin(admin.ModelAdmin):
    list_display = ("number", "cashier", "business_day", "status", "opening_float", "expected_cash", "counted_cash",
                    "difference")
    list_filter = ("branch", "status", "business_day")
    inlines = [CashMovementInline]

    def has_change_permission(self, request, obj=None):
        return False  # review via the API / POS so the rules apply

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Expense)
class ExpenseAdmin(admin.ModelAdmin):
    list_display = ("occurred_at", "branch", "category", "amount", "description", "status", "recorded_by")
    list_filter = ("branch", "category", "status")
